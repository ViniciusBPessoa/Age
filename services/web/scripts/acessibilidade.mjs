/**
 * Roda o axe nas telas principais, com dados, nos dois temas e em duas
 * larguras. Qualquer violação faz o comando falhar.
 *
 * Contraste, nome acessível e papel de cada controle dependem do CSS e
 * do navegador, e o jsdom dos testes não calcula nenhum dos dois.
 *
 *   .\age.ps1 acessibilidade     (ou `make acessibilidade`)
 *
 * Cria a própria conta, com dados fictícios: por isso só roda no projeto
 * `age-smoke`, que o `infra/em-smoke.sh` sobe e apaga.
 */

import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

import { chromium } from "playwright";

const BASE = process.env.BASE;
if (process.env.AGE_PROJETO !== "age-smoke" || !BASE) {
  console.error("Cria conta de teste. Rode `.\\age.ps1 acessibilidade`.");
  process.exit(2);
}
const AXE = readFileSync(
  createRequire(import.meta.url).resolve("axe-core/axe.min.js"),
  "utf8",
);
const REGRAS = [
  "wcag2a",
  "wcag2aa",
  "wcag21a",
  "wcag21aa",
  "wcag22aa",
  "best-practice",
];

/** [nome, rota, o que abrir antes de medir] */
const TELAS = [
  ["conversa vazia", "/chat"],
  ["busca", "/chat", (p) => buscar(p, "calculo")],
  ["semana", "/calendar"],
  [
    "mês",
    "/calendar",
    (p) => p.getByRole("button", { name: "mês", exact: true }).click(),
  ],
  [
    "lista",
    "/calendar",
    (p) => p.getByRole("button", { name: "lista", exact: true }).click(),
  ],
  ["novo compromisso", "/calendar?novo=1&frase=dentista%20amanh%C3%A3%2015h"],
  ["compromisso", "/calendar", abrirCompromisso],
  ["tarefas", "/tasks"],
  ["nova tarefa", "/tasks?nova=1"],
  ["estudo", "/study"],
  ["nova prova", "/study?prova=nova"],
  ["rotinas", "/routines"],
  ["relatório", "/report"],
  ["configurações", "/settings"],
  ["privacidade", "/settings/privacy"],
];
const PUBLICAS = [
  ["entrar", "/login"],
  ["criar conta", "/register"],
  ["esqueci a senha", "/esqueci-senha"],
  ["não existe", "/nao-existe"],
  ["volta do Google", "/oauth/callback/google?error=access_denied"],
  ["sem internet", "/offline.html"],
];

async function buscar(p, termo) {
  await p.keyboard.press("Control+k");
  await p.keyboard.type(termo);
  await p.getByRole("option", { name: /Aula de Cálculo II/ }).waitFor();
}

async function abrirCompromisso(p) {
  await buscar(p, "aula de calculo");
  await p.keyboard.press("Enter");
  await p.getByRole("dialog", { name: "Aula de Cálculo II" }).waitFor();
}

/** Conta nova com um pouco de cada coisa. Devolve a conversa com proposta. */
function povoar(p) {
  return p.evaluate(async (email) => {
    const pedir = async (method, rota, corpo) => {
      const r = await fetch(`/api${rota}`, {
        method,
        headers: { "content-type": "application/json" },
        body: corpo && JSON.stringify(corpo),
      });
      if (!r.ok) throw new Error(`${method} ${rota}: ${r.status} ${await r.text()}`);
      return r.status === 204 ? null : r.json();
    };
    const hora = (dias, h) => {
      const d = new Date();
      d.setDate(d.getDate() + dias);
      d.setHours(h, 0, 0, 0);
      return d.toISOString();
    };
    const dia = (dias) => hora(dias, 12).slice(0, 10);
    await pedir("POST", "/auth/register", {
      email,
      password: "senha-ficticia-123",
      name: "Teste",
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    });
    await pedir("PATCH", "/auth/me", { onboarding_step: 3 });
    await pedir("POST", "/llm/credentials", {
      provider_key: "mock",
      api_key: "chave-ficticia",
    });
    const eventos = [
      ["Aula de Cálculo II", 0, 8, 10, "fixed", "mirtilo"],
      ["Estágio", 0, 13, 19, "fixed", "tangerina"],
      ["Monitoria", 1, 9, 12, "semi_flexible", "banana"],
      ["Academia", 1, 18, 19, "flexible", null],
    ];
    for (const [title, d, de, ate, flexibility, color] of eventos)
      await pedir("POST", "/calendar/events", {
        title,
        start: hora(d, de),
        end: hora(d, ate),
        flexibility,
        color,
      });
    await pedir("POST", "/tasks", { title: "Lista de cálculo", due_date: dia(3) });
    const atrasada = {
      title: "Entregar relatório",
      due_date: dia(-1),
      priority: "high",
    };
    const tarefa = await pedir("POST", "/tasks", atrasada);
    await pedir("POST", "/study/subjects", {
      subject: "Cálculo II",
      topics: [{ name: "Integrais", estimated_min: 60 }],
      deadline: hora(20, 12),
    });
    await pedir("POST", "/study/exams", {
      subject: "Cálculo II",
      start: hora(20, 14),
      end: hora(20, 16),
      weight: 4,
    });
    await pedir("POST", "/routines", {
      title: "Leitura",
      rrule: "FREQ=DAILY",
      duration_min: 30,
      started_at: hora(0, 7),
    });
    // A proposta que fica esperando na agenda e nas tarefas.
    await pedir("POST", `/tasks/${tarefa.id}/schedule`, {
      start: hora(2, 14),
      end: hora(2, 15),
      title: "Entregar relatório",
    });
    const conversa = await pedir("POST", "/conversations", {
      title: "Prova de cálculo",
    });
    await pedir("POST", `/conversations/${conversa.id}/messages`, {
      content: "preciso estudar cálculo II",
    });
    return conversa.id;
  }, `axe-${Date.now()}@exemplo.dev`);
}

const violacoes = new Map();
let medidas = 0;

async function medir(p, nome) {
  // Nada no meio de uma animação: meia opacidade é meio contraste.
  await p.waitForTimeout(400);
  await p.evaluate(AXE);
  const achadas = await p.evaluate(
    (regras) =>
      // `axe` é o global que o script acima criou.
      globalThis.axe
        .run(document, { runOnly: { type: "tag", values: regras } })
        .then((r) =>
          r.violations.flatMap((v) =>
            v.nodes.map((n) => ({
              regra: v.id,
              gravidade: v.impact,
              ajuda: v.help,
              onde: n.target.join(" "),
              porque: n.any.concat(n.all, n.none).map((c) => c.message)[0] ?? "",
            })),
          ),
        ),
    REGRAS,
  );
  medidas += 1;
  for (const v of achadas) {
    const chave = `${v.regra} [${v.gravidade}] ${v.ajuda}\n    ${v.onde}\n    ${v.porque}`;
    violacoes.set(chave, [...(violacoes.get(chave) ?? []), nome]);
  }
}

const navegador = await chromium.launch();
try {
  const inicio = await navegador.newContext({ locale: "pt-BR" });
  const primeira = await inicio.newPage();
  await primeira.goto(`${BASE}/register`);
  const conversa = await povoar(primeira);
  const storageState = await inicio.storageState();
  const logadas = [...TELAS, ["conversa", `/chat/${conversa}`]];

  for (const tema of ["light", "dark"])
    for (const largura of [390, 1440])
      for (const [telas, sessao] of [
        [logadas, storageState],
        [PUBLICAS, undefined],
      ]) {
        const contexto = await navegador.newContext({
          locale: "pt-BR",
          storageState: sessao,
          colorScheme: tema,
          reducedMotion: "reduce",
          viewport: { width: largura, height: 900 },
        });
        await contexto.addInitScript((t) => localStorage.setItem("age-theme", t), tema);
        for (const [nome, rota, abrir] of telas) {
          const p = await contexto.newPage();
          await p.goto(BASE + rota, { waitUntil: "networkidle" });
          await abrir?.(p);
          await medir(p, `${nome} (${largura}, ${tema})`);
          await p.close();
        }
        await contexto.close();
      }
} finally {
  await navegador.close();
}

/* Um defeito costuma acusar dezenas de elementos: três bastam para achar. */
const porRegra = Map.groupBy(violacoes, ([chave]) => chave.split("\n")[0]);
for (const [regra, casos] of porRegra) {
  console.log(`✗ ${regra} (${casos.length} elementos)`);
  for (const [chave, telas] of casos.slice(0, 3))
    console.log(
      `${chave.split("\n").slice(1).join("\n")}\n    em: ${telas.slice(0, 3).join("; ")}\n`,
    );
}
console.log(`${medidas} telas medidas, ${porRegra.size} regras violadas.`);
process.exitCode = violacoes.size > 0 ? 1 : 0;
