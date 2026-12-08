import { apiHeaders, type Outfit } from "@/lib/api";
import { loadSpineRuntime } from "./spineRuntime";
import { StandEngine } from "./StandEngine";

type Upload = { revision: number; controller: AbortController; promise: Promise<boolean> };
const sending = new Map<string, Upload>();

/** Several views can observe the same change. Render and send its full-length reference once. */
export function sendOutfitReference(endpoint: string, outfit: Outfit, revision: number): Promise<boolean> {
  const url = endpoint + "/reference?revision=" + revision;
  const existing = sending.get(endpoint);
  if (existing?.revision === revision) return existing.promise;
  if (existing && existing.revision > revision) return Promise.resolve(false);
  existing?.controller.abort();
  const controller = new AbortController();
  const { signal } = controller;
  const pending = render(outfit, signal).then(async (png) => {
    const response = await fetch(url, { method: "PUT", headers: apiHeaders({ "content-type": "image/png" }), body: png, signal });
    if (!response.ok && response.status !== 409) throw new Error("无法保存当前立绘");
    return response.ok;
  }).catch((error) => {
    if (signal.aborted) return false;
    throw error;
  }).finally(() => {
    if (sending.get(endpoint)?.controller === controller) sending.delete(endpoint);
  });
  sending.set(endpoint, { revision, controller, promise: pending });
  return pending;
}

type Renderer = { canvas: HTMLCanvasElement; engine: StandEngine };
let idle: Renderer | undefined;
let releaseTimer: number | undefined;

function dispose({ canvas, engine }: Renderer) {
  engine.dispose();
  canvas.getContext("webgl")?.getExtension("WEBGL_lose_context")?.loseContext();
  canvas.remove();
}

function releaseIdle() {
  if (idle) dispose(idle);
  idle = undefined;
  window.clearTimeout(releaseTimer);
}

function createRenderer(spine: Awaited<ReturnType<typeof loadSpineRuntime>>): Renderer {
  const canvas = document.createElement("canvas");
  canvas.style.cssText = "position:fixed;left:-2000px;top:0;width:416px;height:608px;pointer-events:none";
  canvas.setAttribute("aria-hidden", "true");
  document.body.append(canvas);
  try {
    const engine = new StandEngine(canvas, spine, "full", 1);
    engine.setStill(true);
    return { canvas, engine };
  } catch (error) {
    canvas.remove();
    throw error;
  }
}

async function render(outfit: Outfit, signal: AbortSignal): Promise<Blob> {
  const spine = await loadSpineRuntime();
  signal.throwIfAborted();
  // Nearby outfit choices can reuse a WebGL context. Concurrent captures get separate engines.
  const renderer = idle ?? createRenderer(spine);
  idle = undefined;
  window.clearTimeout(releaseTimer);
  try {
    await renderer.engine.load(outfit);
    signal.throwIfAborted();
    const png = await renderer.engine.capturePNG();
    releaseIdle();
    idle = renderer;
    releaseTimer = window.setTimeout(releaseIdle, 5000);
    return png;
  } catch (error) {
    dispose(renderer);
    throw error;
  }
}
