type RpcParams = {
  velocity_chat_thread: Record<string, never>;
  velocity_chat_post: { p_client_id: string; p_body: string };
  velocity_chat_seen: { p_message_id: number };
};

export async function velocityRpc<N extends keyof RpcParams>(token: string, name: N, args: RpcParams[N]) {
  const response = await fetch(`${process.env.NEXT_PUBLIC_SUPABASE_URL}/rest/v1/rpc/${name}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      apikey: process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ?? "",
    },
    body: JSON.stringify(args),
    cache: "no-store",
  });
  const result: unknown = await response.json();
  if (response.ok) return { data: result, error: null };
  const error = result && typeof result === "object" && "code" in result && typeof result.code === "string"
    ? { code: result.code } : { code: String(response.status) };
  return { data: null, error };
}
