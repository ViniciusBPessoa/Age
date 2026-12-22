/*
 * Service worker do Age: só a página de "sem internet".
 *
 * Ele NÃO guarda /api, página, imagem nem qualquer dado da pessoa: a
 * única coisa no cache é `offline.html`, igual para todo mundo. Agenda
 * velha mostrada como se fosse a de agora é pior que dizer "sem
 * internet", e o que não é guardado não fica no aparelho depois do sair.
 *
 * Só a navegação passa por aqui. O resto (`/api`, o streaming da
 * conversa, os arquivos do build) segue direto para a rede.
 */
const CACHE = "age-offline-1";
const SEM_INTERNET = "/offline.html";

self.addEventListener("install", (evento) => {
  evento.waitUntil(
    caches
      .open(CACHE)
      .then((c) => c.add(new Request(SEM_INTERNET, { cache: "reload" })))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (evento) => {
  evento.waitUntil(
    caches
      .keys()
      .then((nomes) =>
        Promise.all(nomes.filter((n) => n !== CACHE).map((n) => caches.delete(n))),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (evento) => {
  if (evento.request.mode !== "navigate") return;
  evento.respondWith(
    fetch(evento.request).catch(async () => {
      const pagina = await caches.match(SEM_INTERNET);
      return pagina ?? Response.error();
    }),
  );
});
