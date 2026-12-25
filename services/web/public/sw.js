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

/*
 * Lembrete (§5.12). O conteúdo chega cifrado, é mostrado e não é guardado.
 * O endereço é conferido: só abre tela do próprio Age.
 */
self.addEventListener("push", (evento) => {
  let aviso = {};
  try {
    aviso = evento.data?.json() ?? {};
  } catch {
    // Sem conteúdo legível, ainda é preciso mostrar algo: o navegador
    // desliga quem recebe um aviso e não mostra nada.
  }
  evento.waitUntil(
    self.registration.showNotification(aviso.title || "Age", {
      body: aviso.body || "",
      tag: aviso.tag,
      icon: "/icones/icone-192.png",
      data: { url: aviso.url },
    }),
  );
});

self.addEventListener("notificationclick", (evento) => {
  evento.notification.close();
  const pedido = new URL(
    evento.notification.data?.url || "/calendar",
    self.location.origin,
  );
  const destino =
    pedido.origin === self.location.origin ? pedido.href : self.location.origin;
  evento.waitUntil(
    self.clients
      .matchAll({ type: "window", includeUncontrolled: true })
      .then(async (abertas) => {
        const aba = abertas[0];
        if (!aba) return self.clients.openWindow(destino);
        await aba.focus();
        return aba.navigate(destino).catch(() => self.clients.openWindow(destino));
      }),
  );
});
