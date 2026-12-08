import { redirect } from "next/navigation";

/**
 * 本地单机版没有落地页和登录：打开就是对话列表。
 */
export default function Home() {
  redirect("/conversations");
}
