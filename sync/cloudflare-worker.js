/**
 * Worker Cloudflare — proxy gratuito na frente do Supabase (Zion System).
 *
 * Por que um Worker no meio?
 * 1. A chave anon do Supabase NÃO fica no aplicativo instalado na loja:
 *    ela vive como segredo do Worker e é injetada aqui, no servidor.
 * 2. Leituras (GET) passam por cache de 60 s, economizando requisições
 *    do plano gratuito do Supabase.
 * 3. Um só endereço para o app e para o mobile: trocou o projeto
 *    Supabase, troca-se o segredo aqui, sem reinstalar nada na loja.
 *
 * Segredos (nunca neste arquivo — configure no painel do Cloudflare ou
 * com `wrangler secret put`):
 *   SUPABASE_URL       ex.: https://xyzcompany.supabase.co
 *   SUPABASE_ANON_KEY  chave anon do projeto (NUNCA a service_role key)
 *
 * Deploy (ver SYNC.md para o passo a passo):
 *   wrangler deploy   (com wrangler.toml apontando para este arquivo)
 *   ou cole o conteúdo em Workers & Pages > Create > Worker, no painel.
 *
 * Rotas aceitas: /rest/v1/<tabela> — exatamente o que o Zion System e o
 * app mobile chamam. Qualquer outro caminho devolve 404.
 */

const CACHE_TTL_SEGUNDOS = 60;

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    // Pré-voo CORS (o app e o mobile chamam de origens diferentes).
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders() });
    }

    if (!url.pathname.startsWith("/rest/v1/")) {
      return json({ error: "Rota desconhecida. Use /rest/v1/<tabela>." }, 404);
    }
    if (!env.SUPABASE_URL || !env.SUPABASE_ANON_KEY) {
      return json(
        { error: "Worker sem segredos: configure SUPABASE_URL e SUPABASE_ANON_KEY." },
        500,
      );
    }

    // GET com cache: mesma consulta dentro de 60 s sai do cache do Worker.
    if (request.method === "GET") {
      const cache = caches.default;
      const cached = await cache.match(request);
      if (cached) return cached;
      const resposta = await repassar(request, env);
      if (resposta.ok) {
        const paraCache = resposta.clone();
        paraCache.headers.set("Cache-Control", `public, max-age=${CACHE_TTL_SEGUNDOS}`);
        ctx.waitUntil(cache.put(request, paraCache));
      }
      return comCors(resposta);
    }

    // Escritas (POST/PUT/PATCH/DELETE) nunca passam pelo cache.
    return comCors(await repassar(request, env));
  },
};

async function repassar(request, env) {
  const url = new URL(request.url);
  const destino = new URL(env.SUPABASE_URL.replace(/\/$/, "") + url.pathname + url.search);
  const cabecalhos = new Headers(request.headers);
  // A chave é injetada aqui — o app nunca a vê nem a envia.
  cabecalhos.set("apikey", env.SUPABASE_ANON_KEY);
  cabecalhos.set("Authorization", `Bearer ${env.SUPABASE_ANON_KEY}`);
  cabecalhos.delete("host");
  const corpo = ["GET", "HEAD"].includes(request.method) ? undefined : await request.arrayBuffer();
  const resposta = await fetch(destino, {
    method: request.method,
    headers: cabecalhos,
    body: corpo,
    redirect: "follow",
  });
  return new Response(resposta.body, { status: resposta.status, headers: resposta.headers });
}

function corsHeaders() {
  return {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization, apikey, Prefer",
  };
}

function comCors(resposta) {
  const nova = new Response(resposta.body, { status: resposta.status, headers: resposta.headers });
  for (const [chave, valor] of Object.entries(corsHeaders())) nova.headers.set(chave, valor);
  return nova;
}

function json(objeto, status) {
  return new Response(JSON.stringify(objeto), {
    status,
    headers: { "Content-Type": "application/json", ...corsHeaders() },
  });
}
