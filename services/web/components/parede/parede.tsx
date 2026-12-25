/**
 * Um pedaço da agenda como parede: o ocupado é parede, o livre é
 * janela, e a proposta é janela acesa (/DESIGN.md).
 *
 * É figura, não controle: tudo o que ela mostra existe em texto ao
 * lado, e por isso fica fora da leitura de tela. O clique numa sessão é
 * um atalho de mouse para a caixa de marcação da lista.
 */

"use client";

import { useEffect, useState, type CSSProperties } from "react";

import { IconLock, cx } from "@/components/ui";
import { ocupa } from "@/lib/ocupa";
import { comFaixas, diaDe, horasVisiveis, trechoNoDia, vaos } from "@/lib/parede";
import type { AgeEvent, Flexibility } from "@/lib/types";

import "./parede.css";

export interface Sessao {
  id: string;
  title: string;
  start: string;
  end: string;
  /**
   * `proposto` acesa; `fora` desmarcada; `confirmado` já na agenda;
   * `sumiu` ficou de fora ao aprovar; `saindo` o horário antigo de quem
   * vai mudar ou ser apagado.
   */
  estado: "proposto" | "fora" | "confirmado" | "sumiu" | "saindo";
  flexibility?: Flexibility;
}

const CLASSE: Record<Flexibility, string> = {
  fixed: "age-fixo",
  semi_flexible: "age-semi",
  flexible: "age-flex",
};

const SEMANA = ["dom", "seg", "ter", "qua", "qui", "sex", "sáb"];

export function Parede({
  dias,
  eventos,
  sessoes = [],
  timezone,
  carregando,
  onAlternar,
  rem = 2,
}: {
  /** `yyyy-MM-dd`, no fuso da conta. */
  dias: string[];
  eventos: AgeEvent[];
  sessoes?: Sessao[];
  timezone: string;
  /** Agenda ainda não lida: a parede fica fechada, sem janela nenhuma. */
  carregando?: boolean;
  onAlternar?: (id: string) => void;
  /** Altura de uma hora, em rem. */
  rem?: number;
}) {
  // Só no cliente: o relógio do servidor é outro, e o React acusaria.
  const [agora, setAgora] = useState<Date | null>(null);
  useEffect(() => {
    setAgora(new Date());
    const t = setInterval(() => setAgora(new Date()), 60_000);
    return () => clearInterval(t);
  }, []);
  const hoje = agora ? diaDe(agora.toISOString(), timezone) : null;

  const colunas = dias.map((dia) => {
    const ocupados = eventos.flatMap((ev) => {
      const t = ocupa(ev) ? trechoNoDia(ev.start, ev.end, dia, timezone) : null;
      return t ? [{ ...t, ev, sessao: null }] : [];
    });
    const propostas = sessoes.flatMap((sessao) => {
      const t = trechoNoDia(sessao.start, sessao.end, dia, timezone);
      return t ? [{ ...t, ev: null, sessao }] : [];
    });
    return { dia, ocupados, blocos: comFaixas([...ocupados, ...propostas]) };
  });
  const { a, b } = horasVisiveis(colunas.flatMap((c) => c.blocos));
  const marcas = Array.from({ length: b - a - 1 }, (_, i) => a + i + 1);
  const lugar = (t: { a: number; b: number; faixa?: number; de?: number }) =>
    ({ "--a": t.a, "--b": t.b, "--faixa": t.faixa, "--de": t.de }) as CSSProperties;
  const agoraNoDia = agora
    ? trechoNoDia(
        agora.toISOString(),
        new Date(agora.getTime() + 60_000).toISOString(),
        hoje ?? "",
        timezone,
      )
    : null;

  return (
    <div
      aria-hidden
      className="parede select-none"
      style={
        {
          "--dias": dias.length,
          "--horas": b - a,
          "--inicio": a,
          "--hora": `${rem}rem`,
        } as CSSProperties
      }
    >
      <div className="parede-dias">
        {dias.map((dia) => (
          <span key={dia} data-hoje={dia === hoje || undefined}>
            <b>{Number(dia.slice(8))}</b>
            {SEMANA[new Date(`${dia}T12:00:00`).getDay()]}
          </span>
        ))}
      </div>
      <div className="parede-horas">
        {marcas.map((h) => (
          <span key={h} style={{ top: `calc(${h - a} * var(--hora))` }}>
            {String(h).padStart(2, "0")}h
          </span>
        ))}
      </div>
      <div className="parede-muro">
        {colunas.map(({ dia, ocupados, blocos }) => (
          <div key={dia} className="parede-coluna">
            {carregando
              ? null
              : vaos(ocupados, a, b).map((v) => (
                  <div key={v.a} className="parede-vao" style={lugar(v)} />
                ))}
            {blocos.map((bloco) => {
              const dividido = bloco.de > 1 || undefined;
              if (bloco.ev) {
                const { ev } = bloco;
                return (
                  <div
                    key={ev.id}
                    data-faixa={dividido}
                    className={cx("parede-bloco", CLASSE[ev.flexibility])}
                    style={lugar(bloco)}
                  >
                    <Texto
                      titulo={ev.title}
                      bloco={bloco}
                      rem={rem}
                      fixo={ev.flexibility === "fixed"}
                    />
                  </div>
                );
              }
              const s = bloco.sessao!;
              return (
                <div
                  key={s.id}
                  data-estado={s.estado}
                  data-faixa={dividido}
                  onClick={
                    onAlternar && (s.estado === "proposto" || s.estado === "fora")
                      ? () => onAlternar(s.id)
                      : undefined
                  }
                  className={cx(
                    "parede-bloco parede-sessao",
                    s.estado === "proposto" && "age-luz age-hatch",
                    s.estado === "confirmado" && CLASSE[s.flexibility ?? "flexible"],
                  )}
                  style={lugar(bloco)}
                >
                  <Texto titulo={s.title} bloco={bloco} rem={rem} />
                </div>
              );
            })}
            {dia === hoje && agoraNoDia && agoraNoDia.a > a && agoraNoDia.a < b ? (
              <div
                className="parede-agora"
                style={{ ...lugar({ a: agoraNoDia.a, b: agoraNoDia.a }), height: 0 }}
              />
            ) : null}
          </div>
        ))}
      </div>
    </div>
  );
}

/**
 * O título ocupa as linhas inteiras que cabem no bloco, e a hora só
 * entra se sobrar uma: linha cortada ao meio parece defeito.
 */
function Texto({
  titulo,
  bloco,
  rem,
  fixo,
}: {
  titulo: string;
  bloco: { a: number; b: number };
  rem: number;
  fixo?: boolean;
}) {
  const linhas = Math.max(1, Math.floor(((bloco.b - bloco.a) * rem - 0.4) / 1.05));
  const comHora = linhas >= 3;
  return (
    <>
      <span
        className="parede-titulo"
        style={{ WebkitLineClamp: comHora ? linhas - 1 : linhas }}
      >
        {fixo ? <IconLock className="mr-1 inline h-3 w-3 align-[-1px]" /> : null}
        {titulo}
      </span>
      {comHora ? <small>{relogio(bloco.a)}</small> : null}
    </>
  );
}

/** `10.5` vira `10:30`. */
function relogio(h: number): string {
  const min = Math.round((h % 1) * 60);
  return `${String(Math.floor(h)).padStart(2, "0")}:${String(min).padStart(2, "0")}`;
}
