"""The `eidolon` command: runs the server, and the tools that build its content.

    eidolon                          run the server (same as `eidolon serve`)
    eidolon story import-csv <dir>   import SCTranslationData story CSVs into the story corpus
                                     and report each character's story catalog
    eidolon story import-json <dir>  the same for the game's own script JSON, filling in what
                                     SCTranslationData lacks
    eidolon story sync               import SCTranslationData, then the card, produce and event
                                     episodes it lacks from the ShinyColorsDB mirror; exits 2
                                     if the mirror failed
    eidolon world sync               import the idols, units, president and clerk from
                                     im@sparql and the official unit pages, and the releases
                                     and songs from Lantis (singers it leaves out from
                                     ふじわらはじめ), and the lives from the official
                                     sites with each day's performers from wikiwiki,
                                     into the world setting beside the
                                     character configuration, and report what changed; the
                                     old file stays if a source failed
    eidolon character draft-sheet <id>
                                     have the background model draft a character's sheet
                                     from the episodes she is cast in, for review
    eidolon stand fetch              fetch the stands of each character with an idol that
                                     the build directory lacks from ShinyColorsDB; exits 2
                                     if it could not be reached, keeping what was fetched
    eidolon stand outfits            list the outfits of each character with an idol from
                                     the stands fetched, into the build directory
    eidolon reading draft            draft the readings file beside the character
                                     configuration from the characters' sheets and the
                                     world setting, or fill in the phonemes it lacks and
                                     add who it lacks, leaving the rest as it is (needs
                                     the development dependencies)
    eidolon reembed                  after changing the embedding service, model or
                                     dimensions, embed the story corpus, character facts,
                                     work facts, and memories again from
                                     the text in the database and the world setting
    eidolon eval rerank [--model M]  score the reranker on the calibration set, to set its
                                     thresholds
    eidolon eval judge [--provider P] [--model M] [--only K] [--json F]
                                     ask the judge model the judge eval set's turns and
                                     segments, or only those of kind K, to set its
                                     thresholds and compare models
    eidolon eval memory [--json F]
                                     take the memory eval set's turns on the deployer's
                                     background model, embedder, reranker and judge
                                     model, and count what passes by category
"""

import argparse
import asyncio
import logging
import os
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from eidolon.config import (
    JUDGE_PROVIDERS,
    Settings,
    characters_path_from_env,
    database_path_from_env,
    event_names_path_from_env,
    mirror_cache_path_from_env,
    story_path_from_env,
)
from eidolon.data_access import Database


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command in (None, "serve"):
        return _serve()
    if args.command == "story" and args.action == "sync":
        return asyncio.run(_sync_story(args))
    if args.command == "story":
        return asyncio.run(_import_story(args))
    if args.command == "world":
        return asyncio.run(_sync_world(args))
    if args.command == "character":
        return asyncio.run(_draft_sheet(args))
    if args.command == "stand" and args.action == "fetch":
        return asyncio.run(_stand_fetch(args))
    if args.command == "stand" and args.action == "outfits":
        return _stand_outfits(args)
    if args.command == "reading":
        return _draft_readings(args)
    if args.command == "reembed":
        return asyncio.run(_reembed(args))
    if args.command == "eval" and args.action == "judge":
        return asyncio.run(_eval_judge(args))
    if args.command == "eval" and args.action == "memory":
        return asyncio.run(_eval_memory(args))
    return asyncio.run(_eval_rerank(args))


GRACEFUL_SHUTDOWN_SECONDS = 20
"""How long, in seconds, requests under way are given to finish as the server stops; within
the grace compose gives it (`stop_grace_period` in docker-compose.prod.yml)."""


def _serve() -> int:
    import uvicorn
    from loguru import logger

    from eidolon import server_logs
    from eidolon.app import create_app
    from eidolon.assembly import build

    # Pipecat logs through loguru, which shows everything down to DEBUG unless told
    # otherwise: what users said, and what calls send to services on their own keys.
    logger.remove()
    logger.add(sys.stderr, level="INFO")

    server_logs.configure()

    try:  # missing settings, an unusable DashScope key or Cloudflare token, a broken
        # character configuration
        settings = Settings.from_env()
        settings = asyncio.run(_find_dashscope_region(settings))
        settings = asyncio.run(_check_judge(settings))
        backend = build(settings)
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1
    app = create_app(backend, check_chat=lambda: _check_chat_llm(settings))
    uvicorn.run(
        app,
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
        log_config=server_logs.uvicorn_log_config(),
        # Calls are no requests: they are hung up after, as the backend closes.
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
    )
    return 0


async def _find_dashscope_region(settings: Settings) -> Settings:
    """The settings with the region the deployer's DashScope key works in, found by trying
    it, if Alibaba Cloud Model Studio is to hear calls on it; raises RuntimeError saying
    why, if it cannot."""
    key = settings.stt_key
    if key is None or key.provider != "bailian":
        return settings
    from eidolon.bailian import BailianCheckFailed, find_region
    try:
        region = await find_region(
            key.api_key, settings.bailian_stt_model, settings.proxy.proxy_for("stt")
        )
    except BailianCheckFailed as e:
        # 本地分享版：语音识别是可选功能，密钥不对时只停用它，不让整个软件起不来。
        # 通话打不通时前端会提示「请检查设置里的 API 接口是否正确，并确认账户余额是否充足」。
        print(
            f"提示：阿里云百炼的 DASHSCOPE_API_KEY 用不了（{e}），语音识别暂时停用；"
            "在「设置 → API 接入」改好密钥即可恢复。",
            file=sys.stderr,
        )
        return replace(settings, dashscope_api_key=None)
    return replace(settings, dashscope_region=region)


async def _check_judge(settings: Settings) -> Settings:
    """Tries Cloudflare's or Model Studio's credentials, through the proxy or direct, as
    `.env` has it. 本地分享版：判断模型不可用时只停用它（没有好感度变化），软件照常启动。"""
    from eidolon.judge import JUDGE_TIMEOUT, check_judge
    from eidolon.proxy import open_client

    try:
        async with open_client(settings.proxy.proxy_for("judge"), JUDGE_TIMEOUT) as client:
            await check_judge(settings.judge, client)
    except RuntimeError as e:
        print(
            f"提示：判断模型暂时不可用（{e}），好感度判断暂时停用；"
            "在「设置 → API 接入」改好密钥即可恢复。",
            file=sys.stderr,
        )
        return replace(settings, judge=None)
    return settings


async def _check_chat_llm(settings: Settings) -> None:
    """Run the advisory chat diagnostic on its own client as local pages become ready."""
    # The portable launcher uses this exact local placeholder until first setup.
    if (settings.chat_llm.api_key == "sk-please-fill-in"
            and settings.chat_llm.base_url.rstrip("/") == "http://127.0.0.1:9/v1"):
        return

    from eidolon.llm.providers import LLM_TIMEOUT, check_chat_models, open_chat_models
    from eidolon.proxy import open_client

    proxy = settings.proxy.proxy_for("chat_llm")
    models = open_chat_models(settings.chat_model, open_client(proxy, LLM_TIMEOUT))
    try:
        await check_chat_models(models, settings.chat_model)
    except Exception as e:  # 本地分享版：密钥没填好时先允许启动，进设置页填完即可用
        print(f"提示：对话模型暂时不可用（{e}）；打开软件后在「设置 → API 接入」填写密钥即可。")
    finally:
        await models.aclose()


async def _import_story(args: argparse.Namespace) -> int:
    from eidolon.characters import load_characters
    from eidolon.config import EmbeddingSettings
    from eidolon.corpus import StoryCorpus
    from eidolon.embedding import EmbeddingError, open_embedder
    from eidolon.story_import import import_csv_directory, import_json_directory

    if not args.directory.is_dir():
        print(f"找不到剧情目录 {args.directory}", file=sys.stderr)
        return 1
    try:
        characters = load_characters(args.characters or characters_path_from_env())
        settings = EmbeddingSettings.required_from_env()
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1
    embedder = open_embedder(settings)
    try:
        db = Database(args.db or database_path_from_env())
        try:
            corpus = StoryCorpus(db, embedder)
            import_stories = (
                import_json_directory if args.action == "import-json" else import_csv_directory
            )
            report = await import_stories(args.directory, corpus, characters.values())
            catalogs = {c.name: await corpus.catalog(c.id) for c in characters.values()}
        finally:
            await db.close()
    except EmbeddingError as e:
        print(f"导入中断（已导入的剧情会保留，重新运行即可继续）：{e}", file=sys.stderr)
        return 1
    finally:
        await embedder.aclose()
    for warning in report.warnings:
        print(f"注意：{warning}", file=sys.stderr)
    for entry in report.looks_like_failures:
        print(
            f"注意：{entry.episode_id}「{entry.title}」标题像失败结局，但不在失败结局的规则里，已照常导入",
            file=sys.stderr,
        )
    print(
        f"已导入 {report.imported} 段剧情，跳过 {report.skipped_failures} 段失败结局"
        f"（其中 {report.removed} 段从剧情库移除），新向量化 {report.embedded_passages} 段文本"
    )
    if report.csv_versions_kept:
        print(f"另有 {report.csv_versions_kept} 段剧情已从 CSV 导入（带中文翻译），保留 CSV 版本")
    for name, catalog in catalogs.items():
        episodes = sum(len(source.episodes) for source in catalog)
        print(f"剧情目录 {name}：{len(catalog)} 张卡或活动，{episodes} 段剧情")
    return 0


async def _sync_story(args: argparse.Namespace) -> int:
    from eidolon.characters import load_characters
    from eidolon.config import EmbeddingSettings
    from eidolon.corpus import StoryCorpus
    from eidolon.embedding import EmbeddingError, open_embedder
    from eidolon.mirror import Mirror
    from eidolon.story_sync import load_event_names, sync_stories

    story = args.story or story_path_from_env()
    if not story.is_dir():
        print(f"找不到 SCTranslationData 的剧情目录 {story}", file=sys.stderr)
        return 1
    try:
        characters = load_characters(args.characters or characters_path_from_env())
        event_names = load_event_names(
            args.events or event_names_path_from_env(), required=args.events is not None
        )
        settings = EmbeddingSettings.required_from_env()
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1

    progress = logging.StreamHandler()  # the first sync takes an hour or two
    progress.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
    for name in ("eidolon.story_sync", "eidolon.story_import", "eidolon.mirror"):
        logging.getLogger(name).addHandler(progress)
        logging.getLogger(name).setLevel(logging.INFO)
    embedder = open_embedder(settings)
    mirror = Mirror()
    try:
        db = Database(args.db or database_path_from_env())
        try:
            report = await sync_stories(
                story,
                args.cache or mirror_cache_path_from_env(),
                StoryCorpus(db, embedder),
                characters.values(),
                mirror,
                event_names=event_names,
                idols=args.idol,
            )
        finally:
            await db.close()
    except EmbeddingError as e:
        print(f"同步中断（已导入的剧情和已下载的剧本会保留，重新运行即可继续）：{e}", file=sys.stderr)
        return 1
    finally:
        await mirror.aclose()
        await embedder.aclose()
    for warning in [*report.translated.warnings, *report.untranslated.warnings]:
        print(f"注意：{warning}", file=sys.stderr)
    translated, untranslated = report.translated, report.untranslated
    print(
        f"汉化版：新增 {translated.added} 段，更新 {translated.imported - translated.added} 段"
        f"（其中 {translated.untranslated_replaced} 段取代了原文剧情），"
        f"跳过 {translated.skipped_failures} 段失败结局（其中 {translated.removed} 段从剧情库移除）"
    )
    print(
        f"原文剧情：下载 {report.downloaded} 个剧本，新增 {untranslated.added} 段，"
        f"更新 {untranslated.imported - untranslated.added} 段；"
        f"本次检查的卡牌和相册中有 {report.translations_kept} 段已有汉化版，保留汉化版"
    )
    if report.missing:
        print(f"卡牌列出的剧本中有 {report.missing} 个镜像和官方 CDN 上都还没有，下次同步再试")
    if report.album_missing:
        print(f"相册列出的剧本中有 {report.album_missing} 个镜像和官方 CDN 上都没有，相册有变化时再试")
    if report.unnamed_events:
        events = "、".join(f"{event:03d}" for event in report.unnamed_events)
        print(f"活动名对照表里还没有这些活动，暂用「活动剧情 NNN」：{events}")
    if suspects := report.looks_like_failures:
        print(f"以下 {len(suspects)} 段培育剧情标题像失败结局，但不在失败结局的规则里，已照常导入，请人工核对：")
        for entry in suspects:
            print(f"  {entry.episode_id}「{entry.title}」")
    print(
        f"共跳过 {report.skipped_failures} 段失败结局，新向量化 {report.embedded_passages} 段文本"
    )
    if report.mirror_error is not None:
        print(
            f"无法从镜像拉取原文剧情（汉化版已照常导入，下次同步会接着拉取）：{report.mirror_error}",
            file=sys.stderr,
        )
        return 2
    return 0


async def _sync_world(args: argparse.Namespace) -> int:
    from datetime import date

    from eidolon import world_sync
    from eidolon.world import world_path

    path = world_path(args.characters or characters_path_from_env())
    client = world_sync.open_client()
    try:
        report = await world_sync.sync_world(path, client, date.today())
    except world_sync.WorldSyncError as e:
        print(f"导入失败，资料文件没有改动：{e}", file=sys.stderr)
        return 1
    finally:
        await client.aclose()
    for line in report.lines():
        print(line)
    return 0


async def _stand_fetch(args: argparse.Namespace) -> int:
    from eidolon.characters import load_characters
    from eidolon.config import stand_build_path_from_env
    from eidolon.mirror import Mirror
    from eidolon.stand_fetch import ProgressHandler, fetch_stands

    progress = ProgressHandler()  # the first fetch takes a quarter of an hour or so
    progress.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
    for name in ("eidolon.stand_fetch", "eidolon.mirror"):
        logging.getLogger(name).addHandler(progress)
        logging.getLogger(name).setLevel(logging.INFO)
    mirror = Mirror()
    try:
        characters = load_characters(
            args.characters or characters_path_from_env(), require_sheets=False
        )
        report = await fetch_stands(args.build or stand_build_path_from_env(), characters.values(), mirror)
    except (RuntimeError, OSError) as e:  # SourceLayoutError, a broken character configuration
        print(e, file=sys.stderr)
        return 1
    finally:
        await mirror.aclose()
    for skipped in report.skipped:
        print(f"注意：{skipped}", file=sys.stderr)
    print(f"拉取了 {len(report.fetched)} 套新衣装（{report.fetched_bytes / 1_000_000:.1f} MB）")
    if report.error:
        print(
            f"没能从 ShinyColorsDB 拉取完新卡（已拉取的都保留，下次同步再拉剩下的）：{report.error}",
            file=sys.stderr,
        )
        return 2
    return 0


def _stand_outfits(args: argparse.Namespace) -> int:
    from eidolon.characters import load_characters
    from eidolon.config import stand_build_path_from_env
    from eidolon.stand_outfits import list_path, make_outfit_lists

    try:
        characters = load_characters(
            args.characters or characters_path_from_env(), require_sheets=False
        )
        build = args.build or stand_build_path_from_env()
        report = make_outfit_lists(build, characters.values())
    except (RuntimeError, OSError) as e:  # SourceLayoutError, a broken character configuration
        print(e, file=sys.stderr)
        return 1
    for warning in report.warnings:
        print(f"注意：{warning}", file=sys.stderr)
    if not report.lists:
        print("角色配置里没有配 idol_id 的角色，没有生成衣装清单")
    for outfits in report.lists:
        print(
            f"{outfits.character}：{len(outfits.cards)} 张卡，{len(outfits.outfits)} 套衣装"
            f"（{build / list_path(outfits.idol_id)}）"
        )
    return 0


def _draft_readings(args: argparse.Namespace) -> int:
    from eidolon.characters import load_characters
    from eidolon.readings import load_readings, readings_path
    from eidolon.world import load_world, world_path

    try:
        from eidolon.reading_draft import draft_readings, write_readings

        import pyopenjtalk  # noqa: F401
    except ImportError:
        print(
            "生成读音要用开发依赖里的 pyopenjtalk-plus：在 backend 下运行 uv sync，"
            "再用 uv run eidolon reading draft",
            file=sys.stderr,
        )
        return 1
    characters_path = args.characters or characters_path_from_env()
    path = readings_path(characters_path)
    try:
        characters = load_characters(characters_path, require_sheets=False)
        world = load_world(world_path(characters_path))
        existing = load_readings(path)
    except RuntimeError as e:  # a broken character configuration, world setting or file
        print(e, file=sys.stderr)
        return 1
    readings, report = draft_readings(existing, characters.values(), world)
    write_readings(path, readings)
    print(f"写入了 {path}，共 {len(readings)} 条")
    if report.added:
        print(f"新增 {len(report.added)} 条：{'、'.join(report.added)}")
    if report.filled:
        print(f"补上音素 {len(report.filled)} 条：{'、'.join(report.filled)}")
    if report.unread:
        print(
            f"这几位的人设开头没有「名字（せい めい）」，没有生成，请手写："
            f"{'、'.join(report.unread)}"
        )
    if world is None:
        print("没有世界设定（eidolon world sync），组合名和工作人员没有生成")
    return 0


async def _draft_sheet(args: argparse.Namespace) -> int:
    from eidolon.characters import load_characters
    from eidolon.config import LLMSettings
    from eidolon.corpus import StoryCorpus
    from eidolon.embedding import NoEmbedder
    from eidolon.llm import LLMError
    from eidolon.llm.providers import open_llm
    from eidolon.sheet_draft import (
        DEFAULT_BUDGET,
        CannotWrite,
        NoEpisodes,
        SheetReviewed,
        check_output,
        draft_sheet,
    )

    try:
        characters = load_characters(
            args.characters or characters_path_from_env(), require_sheets=False
        )
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1
    character = characters.get(args.character_id)
    if character is None:
        print(f"角色配置里没有 {args.character_id}（有 {'、'.join(characters)}）", file=sys.stderr)
        return 1
    target = args.output or character.sheet_path
    assert target is not None, "characters come from a configuration file"
    budget = args.budget or DEFAULT_BUDGET
    if budget < 1000:
        print("--budget 至少为 1000", file=sys.stderr)
        return 1
    try:  # before anything is spent on it
        path = check_output(target, args.force)
    except SheetReviewed as e:
        print(f"{e}，不会覆盖；确实要重新生成请加 --force", file=sys.stderr)
        return 1
    except CannotWrite as e:
        print(e, file=sys.stderr)
        return 1
    try:
        llm_settings = LLMSettings.background_from_env()
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1

    progress = logging.StreamHandler()  # drafting takes minutes; say how far it has got
    progress.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
    logging.getLogger("eidolon.sheet_draft").addHandler(progress)
    logging.getLogger("eidolon.sheet_draft").setLevel(logging.INFO)
    llm = open_llm(llm_settings)
    db = Database(args.db or database_path_from_env())
    try:
        report = await draft_sheet(
            character, StoryCorpus(db, NoEmbedder()), llm, output=path, overwrite=args.force,
            budget=budget,
        )
    except (NoEpisodes, LLMError) as e:
        print(e, file=sys.stderr)
        return 1
    finally:
        await db.close()
        await llm.aclose()
    sampled = (
        f"（素材太多，均匀抽取了其中 {report.episodes_read} 段）"
        if report.episodes_read < report.episodes_cast
        else ""
    )
    print(
        f"已根据 {character.name} 出场的 {report.episodes_cast} 段剧情{sampled}生成人设初稿，"
        f"共请求后台模型 {report.requests} 次：{path}"
    )
    print("请人工校对，校对完成后删除文件第一行的草稿标记。")
    return 0


async def _reembed(args: argparse.Namespace) -> int:
    from eidolon.characters import load_characters
    from eidolon.config import EmbeddingSettings
    from eidolon.embedding import EmbeddingError, open_embedder
    from eidolon.reembed import reembed
    from eidolon.world import load_world, world_path

    try:
        characters_path = args.characters or characters_path_from_env()
        characters = load_characters(characters_path)
        world = load_world(world_path(characters_path))
        settings = EmbeddingSettings.required_from_env()
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1

    progress = logging.StreamHandler()  # a whole corpus takes a while
    progress.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
    logging.getLogger("eidolon.reembed").addHandler(progress)
    logging.getLogger("eidolon.reembed").setLevel(logging.INFO)
    embedder = open_embedder(settings)
    try:
        report = await reembed(
            args.db or database_path_from_env(), characters.values(), embedder, world=world
        )
    except EmbeddingError as e:
        print(
            f"重新向量化中断（已完成的部分会保留，旧向量没有删除，重新运行即可继续）：{e}",
            file=sys.stderr,
        )
        return 1
    finally:
        await embedder.aclose()
    print(f"向量化模型：{embedder.model}")
    for each in report.embedded:
        print(f"{each.label}：新向量化 {each.count} {each.unit}")
    print(f"删除了其他模型的 {report.forgotten} 个向量")
    return 0


async def _eval_rerank(args: argparse.Namespace) -> int:
    from dataclasses import replace

    from eidolon.characters import load_characters
    from eidolon.config import EmbeddingSettings, RerankSettings
    from eidolon.embedding import EmbeddingError, open_embedder
    from eidolon.rerank import RerankError, SiliconFlowReranker, thresholds_for
    from eidolon.rerank_eval import CalibrationError, evaluate, load_calibration, report
    from eidolon.retrieval import open_reference_sources
    from eidolon.world import load_world, world_path

    try:
        characters_path = args.characters or characters_path_from_env()
        characters = load_characters(characters_path)
        world = load_world(world_path(characters_path))
        calibration = load_calibration(args.file, world)
        embedding = EmbeddingSettings.required_from_env()
        rerank = RerankSettings.from_env()
        if rerank is None:
            raise RuntimeError("环境变量 SILICONFLOW_API_KEY 未设置（重排需要）")
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1
    if args.model:
        rerank = replace(rerank, model=args.model)
    warnings = logging.StreamHandler()  # missing vectors skew the calibration
    warnings.setFormatter(logging.Formatter("注意：%(message)s"))
    logging.getLogger("eidolon.retrieval").addHandler(warnings)
    embedder = open_embedder(embedding)
    reranker = SiliconFlowReranker(rerank.api_key, rerank.model, rerank.base_url)
    db = Database(args.db or database_path_from_env())
    try:
        sources = open_reference_sources(db, embedder, characters.values(), world)
        results = await evaluate(calibration, characters, reranker, sources)
    except (CalibrationError, EmbeddingError, RerankError) as e:
        print(e, file=sys.stderr)
        return 1
    finally:
        await db.close()
        await embedder.aclose()
        await reranker.aclose()
    print(report(results, rerank.model, thresholds_for(rerank)))
    return 0


async def _eval_judge(args: argparse.Namespace) -> int:
    import json

    from eidolon.characters import load_characters
    from eidolon.config import (
        CLOUDFLARE_JUDGE_MODELS,
        CloudflareJudgeSettings,
        EmotionSettings,
        judge_from_env,
    )
    from eidolon.judge import judge_thresholds, open_judge, warn_if_uncalibrated
    from eidolon.judge_eval import (
        JudgeEvalError,
        evaluate,
        load_judge_eval,
        only,
        report,
        summarize,
    )

    try:
        characters = load_characters(args.characters or characters_path_from_env())
        judge_eval = load_judge_eval(args.file, characters)
        if args.only:
            judge_eval = only(judge_eval, args.only)
        emotion = EmotionSettings.from_env()
        judge = judge_from_env(args.provider)
        if judge is None:
            raise RuntimeError("环境变量 JEV_API_KEY 未设置（判断模型需要）")
        if args.model:
            if isinstance(judge, CloudflareJudgeSettings) and args.model not in CLOUDFLARE_JUDGE_MODELS:
                raise RuntimeError(
                    f"Cloudflare 的判断模型只能是 {'、'.join(CLOUDFLARE_JUDGE_MODELS)}，而不是 {args.model}"
                )
            judge = replace(judge, model=args.model)
    except (RuntimeError, JudgeEvalError) as e:
        print(e, file=sys.stderr)
        return 1
    warnings = logging.StreamHandler()  # a model without thresholds of its own
    warnings.setFormatter(logging.Formatter("注意：%(message)s"))
    logging.getLogger("eidolon.judge").addHandler(warnings)
    warn_if_uncalibrated(judge.model)
    thresholds = judge_thresholds(judge, emotion)
    model = open_judge(judge)
    try:
        results = await evaluate(judge_eval, characters, model, thresholds)
    finally:
        await model.aclose()
    summary = summarize(results, judge.model, thresholds)
    print(report(results, summary))
    if args.json:
        args.json.write_text(
            json.dumps(results.to_json(summary), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"\n结果已写入 {args.json}")
    return 0


async def _eval_memory(args: argparse.Namespace) -> int:
    import json
    import tempfile

    from eidolon.characters import load_characters
    from eidolon.config import EmbeddingSettings, LLMSettings, RerankSettings, judge_from_env
    from eidolon.embedding import open_embedder
    from eidolon.judge import judge_thresholds_for, open_judge, warn_if_uncalibrated
    from eidolon.llm.providers import open_llm
    from eidolon.memory_eval import (
        MemoryEvalError,
        MemoryServices,
        evaluate,
        load_memory_eval,
        report,
        summarize,
    )
    from eidolon.rerank import SiliconFlowReranker, thresholds_for

    try:
        characters = load_characters(args.characters or characters_path_from_env())
        memory_eval = load_memory_eval(args.file, characters)
    except (RuntimeError, MemoryEvalError) as e:
        print(e, file=sys.stderr)
        return 1
    try:
        background = LLMSettings.background_from_env()
        embedding = EmbeddingSettings.required_from_env()
        rerank = RerankSettings.from_env()
        if rerank is None:
            raise RuntimeError("环境变量 SILICONFLOW_API_KEY 未设置（重排需要）")
        judge = judge_from_env()
        if judge is None:
            raise RuntimeError("环境变量 JEV_API_KEY 未设置（判断模型需要）")
    except RuntimeError as e:
        print(f"记忆评测要用部署者配置的背景模型、向量化、重排和判断模型：{e}", file=sys.stderr)
        return 1
    warnings = logging.StreamHandler()  # a model without thresholds of its own
    warnings.setFormatter(logging.Formatter("注意：%(message)s"))
    logging.getLogger("eidolon.judge").addHandler(warnings)
    warn_if_uncalibrated(judge.model)
    llm = open_llm(background)
    embedder = open_embedder(embedding)
    reranker = SiliconFlowReranker(rerank.api_key, rerank.model, rerank.base_url)
    judge_model = open_judge(judge)
    services = MemoryServices(
        background_llm=llm,
        embedder=embedder,
        reranker=reranker,
        rerank_thresholds=thresholds_for(rerank),
        judge_model=judge_model,
        judge_thresholds=judge_thresholds_for(judge.model),
    )
    models = {
        "background": background.model, "judge": judge.model, "embedding": embedding.model,
        "rerank": rerank.model,
    }
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as workdir:
            results = await evaluate(
                memory_eval, characters, services, Path(workdir),
                lambda case: print(case, file=sys.stderr, flush=True),
            )
    except MemoryEvalError as e:
        print(e, file=sys.stderr)
        return 1
    finally:
        await llm.aclose()
        await embedder.aclose()
        await reranker.aclose()
        await judge_model.aclose()
    summary = summarize(results, models)
    print(report(results, summary))
    if args.json:
        args.json.write_text(
            json.dumps(results.to_json(summary), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"\n结果已写入 {args.json}")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="eidolon", description="Eidolon-SC 后端")
    parser.add_argument(
        "--db", type=Path, help="数据库文件（默认取环境变量 EIDOLON_DATABASE_PATH）"
    )
    commands = parser.add_subparsers(dest="command", metavar="命令")
    commands.add_parser("serve", help="启动服务（默认）")

    story = commands.add_parser("story", help="管理剧情库").add_subparsers(
        dest="action", required=True, metavar="操作"
    )
    import_csv = story.add_parser(
        "import-csv", help="导入 SCTranslationData 格式的剧情 CSV 目录（可重复执行）"
    )
    import_csv.add_argument("directory", type=Path, help="剧情 CSV 所在目录，例如 data/story")
    import_json = story.add_parser(
        "import-json",
        help="导入游戏原始剧本 JSON 目录，补全 SCTranslationData 缺少的剧情（可重复执行）",
    )
    import_json.add_argument(
        "directory",
        type=Path,
        help="剧本 JSON 所在目录；文件路径需含剧本编号，如 produce_events/100100101.json",
    )
    sync = story.add_parser(
        "sync",
        help="导入 SCTranslationData 的汉化版，再从 ShinyColorsDB 镜像补齐缺少的卡牌剧情、培育剧情和活动剧情"
        "（可重复执行；镜像连不上时退出码为 2）",
    )
    sync.add_argument(
        "--story",
        type=Path,
        help="SCTranslationData 的剧情目录（默认取环境变量 EIDOLON_STORY_PATH）",
    )
    sync.add_argument(
        "--cache",
        type=Path,
        help="镜像剧本的本地缓存目录（默认取环境变量 EIDOLON_MIRROR_CACHE_PATH），不要放进仓库",
    )
    sync.add_argument(
        "--idol",
        type=int,
        action="append",
        help="只从镜像同步这位偶像的卡牌和相册，不同步活动剧情（镜像 API 的偶像编号，例如 1 是櫻木真乃），可重复",
    )
    sync.add_argument(
        "--events",
        type=Path,
        help="活动名对照表（默认取环境变量 EIDOLON_EVENT_NAMES_PATH；默认的文件不存在时活动用占位名）",
    )
    for command in (import_csv, import_json, sync):
        command.add_argument(
            "--characters",
            type=Path,
            help="角色配置文件（默认取环境变量 EIDOLON_CHARACTERS_PATH）",
        )

    world = commands.add_parser("world", help="管理世界设定").add_subparsers(
        dest="action", required=True, metavar="操作"
    )
    world_sync = world.add_parser(
        "sync",
        help="从 im@sparql 和官方组合页导入偶像、组合、社长和事务员，从 Lantis（和 ふじわらはじめ）导入唱片和歌曲，"
        "从偶像大师官方门户和旧官方站导入演出、从 wikiwiki 导入逐日出演者，"
        "写入角色配置旁边的 world.json，"
        "并打印导入报告（任何来源失败时不改动旧文件）",
    )
    world_sync.add_argument(
        "--characters",
        type=Path,
        help="角色配置文件，资料写在它旁边（默认取环境变量 EIDOLON_CHARACTERS_PATH）",
    )

    character = commands.add_parser("character", help="管理角色").add_subparsers(
        dest="action", required=True, metavar="操作"
    )
    draft = character.add_parser(
        "draft-sheet", help="用后台模型根据角色出场的剧情生成人设初稿，写入人设文件"
    )
    draft.add_argument("character_id", help="角色标识，例如 mano")
    draft.add_argument(
        "--characters",
        type=Path,
        help="角色配置文件（默认取环境变量 EIDOLON_CHARACTERS_PATH）",
    )
    draft.add_argument(
        "--output",
        type=Path,
        help="写到这个文件，而不是角色配置里的人设文件（例如在人设目录只读的容器里）",
    )
    draft.add_argument("--force", action="store_true", help="覆盖已经校对过的人设")
    draft.add_argument(
        "--budget",
        type=int,
        help="每次请求后台模型最多带多少字的剧情素材（默认 40000，至少 1000），超出时分批总结",
    )

    stand = commands.add_parser("stand", help="同步立绘素材").add_subparsers(
        dest="action", required=True, metavar="操作"
    )
    fetch = stand.add_parser(
        "fetch",
        help="从 ShinyColorsDB 为配了 idol_id 的角色拉取还没有的私服和演出服，存进整理目录的 source/（可重复执行）",
    )
    outfits = stand.add_parser(
        "outfits",
        help="从拉取到的立绘为配了 idol_id 的角色生成衣装清单，写进整理目录的 outfits/<idol_id>.json（可重复执行）",
    )
    for command in (fetch, outfits):
        command.add_argument(
            "--characters",
            type=Path,
            help="角色配置文件（默认取环境变量 EIDOLON_CHARACTERS_PATH）",
        )
    for command in (fetch, outfits):
        command.add_argument(
            "--build",
            type=Path,
            help="拉取的立绘、衣装清单和缩略图的整理目录（默认取环境变量 EIDOLON_STAND_BUILD_PATH，没有时是 ../corpus/stand），"
            "不要放进仓库",
        )

    reading = commands.add_parser("reading", help="管理读音").add_subparsers(
        dest="action", required=True, metavar="操作"
    )
    reading_draft = reading.add_parser(
        "draft",
        help="从人设开头的「名字（せい めい）」和世界设定生成角色配置旁边的读音文件 readings.toml 的初稿；"
        "已有文件时只给音素为空的条目补上音素、补进文件里还没有的角色和组合，已有音素的条目不动"
        "（要用开发依赖：uv run eidolon reading draft）",
    )
    reading_draft.add_argument(
        "--characters",
        type=Path,
        help="角色配置文件（默认取环境变量 EIDOLON_CHARACTERS_PATH）",
    )

    evaluation = commands.add_parser("eval", help="评估检索和判断效果").add_subparsers(
        dest="action", required=True, metavar="操作"
    )
    rerank = evaluation.add_parser(
        "rerank",
        help="用校准数据集对着本地的剧情库打印重排分数分布，用来定重排阈值",
    )
    rerank.add_argument(
        "--model", help="重排模型（默认取环境变量 RERANK_MODEL），例如 Qwen/Qwen3-Reranker-0.6B"
    )
    rerank.add_argument(
        "--file",
        type=Path,
        default=Path("eval/rerank-calibration.toml"),
        help="校准数据集（默认 eval/rerank-calibration.toml）",
    )
    rerank.add_argument(
        "--characters",
        type=Path,
        help="角色配置文件（默认取环境变量 EIDOLON_CHARACTERS_PATH）",
    )

    judge = evaluation.add_parser(
        "judge",
        help="用判断模型的 eval 集逐条问判断模型，打印准确率和概率分布，用来定阈值、比较各家模型",
    )
    judge.add_argument(
        "--provider",
        choices=JUDGE_PROVIDERS,
        help="判断模型的服务商（默认取环境变量 JUDGE_PROVIDER），方便同一份配置轮流跑",
    )
    judge.add_argument(
        "--model",
        help="判断模型（默认取环境变量 JEV_MODEL 或 CLOUDFLARE_JUDGE_MODEL），"
        "例如 typesafe/jev-1.13、clef、clef-flash",
    )
    judge.add_argument(
        "--file",
        type=Path,
        default=Path("eval/judge.toml"),
        help="判断模型的 eval 集（默认 eval/judge.toml）",
    )
    judge.add_argument(
        "--only",
        choices=["retrieval", "emotion", "affinity", "photo", "considerate"],
        action="append",
        help="只跑这一类用例（可以写几次，默认全跑），例如 --only photo",
    )
    judge.add_argument(
        "--characters",
        type=Path,
        help="角色配置文件（默认取环境变量 EIDOLON_CHARACTERS_PATH）",
    )
    judge.add_argument("--json", type=Path, help="把逐条结果和汇总写成 JSON 文件，方便对比")

    memory = evaluation.add_parser(
        "memory",
        help="用记忆评测集按真实回合的路径跑提炼和召回，按题型打印通过数，用来和提交的基线比较"
        "（用部署者配置的背景模型、向量化、重排和判断模型，记忆写在临时数据库里）",
    )
    memory.add_argument(
        "--file",
        type=Path,
        default=Path("eval/memory.toml"),
        help="记忆评测集（默认 eval/memory.toml）",
    )
    memory.add_argument(
        "--characters",
        type=Path,
        help="角色配置文件（默认取环境变量 EIDOLON_CHARACTERS_PATH）",
    )
    memory.add_argument(
        "--json", type=Path, help="把逐条结果和汇总写成 JSON 文件（基线就是这样提交的）"
    )

    reembed = commands.add_parser(
        "reembed",
        help="换了向量化服务、模型或维度后，用库里的原文重新向量化剧情库、角色资料、歌曲唱片和演出、记忆"
        "（可中断、可重复执行；服务不必停止）",
    )
    reembed.add_argument(
        "--characters",
        type=Path,
        help="角色配置文件（默认取环境变量 EIDOLON_CHARACTERS_PATH）",
    )
    return parser


if __name__ == "__main__":
    sys.exit(main())
