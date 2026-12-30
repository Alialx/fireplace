"use client";

import Link from "next/link";
import { type MouseEvent, type ReactNode, useEffect, useState } from "react";
import { REPOSITORIES, VIEWS } from "@/components/choices";
import { FlameDrawing } from "@/components/flame";

const STOCKINGS = [477, 653, 823];
const PRESENTS = [
  { x: 380, y: 908, tag: 40 },
  { x: 838, y: 912, tag: 100 },
];
const SPARKS = [[6, -34], [52, -46], [100, -44], [146, -30], [176, 4]];

const STOCKING =
  "M-50,68 L-6,34 C-12,8 -8,-6 0,-5 C9,-4 9,14 4,31 C12,42 18,52 22,62 C30,86 46,108 49,130 C51,160 24,186 -2,198 C-20,207 -44,204 -47,186 C-50,166 -26,160 -23,140 L-36,97Z";

const LIGHTS = [
  [305, 519], [363, 466], [390, 436], [513, 463], [773, 438], [865, 470], [920, 467], [972, 520],
  [1026, 729], [985, 769], [1045, 770], [1005, 787], [1064, 804], [985, 833], [1039, 814], [957, 826],
];

// Each flame: where it stands, its width and height, and how fast it moves.
const FLAMES = [
  { color: "#ef7f2b", tongues: [[590, 50, 92, 1.3], [622, 60, 132, 1.7], [657, 66, 150, 1.45], [694, 60, 136, 1.9], [725, 50, 98, 1.2]] },
  { color: "#ffb038", tongues: [[606, 44, 80, 1.1], [638, 50, 112, 1.35], [674, 52, 118, 1], [708, 44, 84, 1.25]] },
  { color: "#ffe28a", tongues: [[628, 34, 60, 0.9], [657, 42, 84, 0.75], [687, 34, 62, 0.85]] },
  { color: "#fffbe6", tongues: [[657, 26, 48, 0.7]] },
];

const EMBERS = [[596, 2.6], [618, 3.4], [641, 2.2], [662, 3], [681, 2.4], [703, 3.6], [722, 2.8]];

function tongue(x: number, width: number, height: number) {
  const w = width / 2;
  const y = (part: number) => 870 - height * part;
  return (
    `M${x},${y(1)} C${x + w * 0.2},${y(0.72)} ${x + w},${y(0.55)} ${x + w},${y(0.24)} ` +
    `C${x + w},${y(-0.04)} ${x - w},${y(-0.04)} ${x - w},${y(0.24)} ` +
    `C${x - w},${y(0.5)} ${x - w * 0.25},${y(0.62)} ${x},${y(1)}Z`
  );
}

/** Starts repeated parts at different moments, so they don't move together. */
const offset = (index: number, seconds: number) => ({ animationDelay: `${-((index * 0.37) % 1) * seconds}s` });

/** The drawing, then its children, then plain links to the pages for phones. */
export function FireplaceDoodle({ children }: { children: ReactNode }) {
  const [selected, setSelected] = useState<string>();
  const [closed, setClosed] = useState<string>(); // stays shut while the mouse is still on it
  const [warning, setWarning] = useState(false);

  useEffect(() => {
    const name = new URLSearchParams(window.location.search).get("repo");
    if (name && REPOSITORIES.some((each) => each.name === name)) setSelected(name);
  }, []);

  useEffect(() => {
    if (!warning) return;
    const timer = setTimeout(() => setWarning(false), 4000);
    return () => clearTimeout(timer);
  }, [warning]);

  /** The agents are shown at work on a repository, so one has to be selected. */
  function needsRepository(event: MouseEvent) {
    if (selected) return;
    event.preventDefault();
    setWarning(true);
  }

  /** Selects the repository, or unselects it when it was selected already. */
  function toggle(name: string) {
    const unselect = name === selected;
    setSelected(unselect ? undefined : name);
    setClosed(unselect ? name : undefined);
    setWarning(false);
    window.history.replaceState(null, "", unselect ? "/" : `?repo=${name}`); // kept when the visitor comes back
  }

  const link = (href: string) => (selected ? `${href}?repo=${selected}` : href);

  return (
    <>
      <div className="doodle">
        <div className="drawing">
          <svg viewBox="170 130 1000 950">
            <defs>
              <clipPath id="stove-window">
                <path d="M569,865 L569,729 C612,717 700,717 744,729 L744,865Z" />
              </clipPath>
              <radialGradient id="warm">
                <stop offset="0" stopColor="#ffb648" stopOpacity=".75" />
                <stop offset="1" stopColor="#ffb648" stopOpacity="0" />
              </radialGradient>
              <radialGradient id="bulb">
                <stop offset="0" stopColor="#fff3b8" />
                <stop offset=".35" stopColor="#ffd95e" stopOpacity=".75" />
                <stop offset="1" stopColor="#ffd95e" stopOpacity="0" />
              </radialGradient>
            </defs>

            <image href="/doodle/back.webp" x="170" y="130" width="1000" height="950" />
            {/* Pinecone's own file. Its rules allow resizing, but no turning, recolouring or effects. */}
            <image className="logo" href="/pinecone-logomark-black.svg" x="736" y="337" width="48" height="52" />

            <g className="art" aria-hidden="true">
              <ellipse className="firelight" cx="657" cy="800" rx="260" ry="190" fill="url(#warm)" />
              <g clipPath="url(#stove-window)">
                {FLAMES.map(({ color, tongues }) =>
                  tongues.map(([x, width, height, seconds], index) => (
                    <path
                      key={`${color}-${x}`}
                      className="tongue"
                      d={tongue(x, width, height)}
                      fill={color}
                      style={{ animationDuration: `${seconds}s`, ...offset(index, seconds) }}
                    />
                  )),
                )}
                {EMBERS.map(([x, seconds], index) => (
                  <circle
                    key={x}
                    className="ember"
                    cx={x}
                    cy="850"
                    r="3"
                    style={{ animationDuration: `${seconds}s`, ...offset(index, seconds) }}
                  />
                ))}
              </g>
              <image href="/doodle/logs.webp" x="570" y="815" width="180" height="60" />

              {[[386, 322], [879, 308]].map(([x, top], index) => (
                <g key={x}>
                  <circle className="halo" cx={x} cy={top - 34} r="78" fill="url(#warm)" style={offset(index, 2.3)} />
                  <g className="flame" style={offset(index, 1.9)}>
                    <path
                      fill="#f9a93c"
                      d={`M${x},${top - 72} C${x + 8},${top - 52} ${x + 23},${top - 42} ${x + 17},${top - 20} C${x + 12},${top - 5} ${x - 12},${top - 5} ${x - 16},${top - 22} C${x - 20},${top - 40} ${x - 4},${top - 50} ${x},${top - 72}Z`}
                    />
                    <path
                      fill="#fff0b0"
                      d={`M${x},${top - 44} C${x + 9},${top - 28} ${x + 9},${top - 16} ${x},${top - 11} C${x - 9},${top - 16} ${x - 9},${top - 28} ${x},${top - 44}Z`}
                    />
                  </g>
                </g>
              ))}

              {LIGHTS.map(([x, y], index) => (
                <g key={`${x}-${y}`}>
                  <circle cx={x} cy={y} r="6.5" fill="#d9a441" stroke="#8a6420" strokeWidth="1.5" />
                  <circle className="light" cx={x} cy={y} r="25" fill="url(#bulb)" style={offset(index, 2.8)} />
                </g>
              ))}
            </g>

            {VIEWS.map((view, index) => (
              <Link
                key={view.href}
                href={link(view.href)}
                aria-label={`Step ${index + 1}, ${view.name}: ${view.about}`}
                className="stocking"
              >
                <g transform={`translate(${STOCKINGS[index]},514)`}>
                  <g className="swing">
                    <image href={`/doodle/stocking-${index + 1}.webp`} x="-70" y="-14" width="160" height="245" />
                    <path d={STOCKING} />
                  </g>
                </g>
              </Link>
            ))}
            <Link href={link("/agents")} aria-label="Meet the agents" className={warning ? "sprite warn" : "sprite"} onClick={needsRepository}>
              <rect x="880" y="162" width="286" height="284" fill="transparent" />
              <path d="M886,166 L1160,162 C1168,186 1167,212 1161,234 L1030,236 L1012,262 L1000,237 L887,238 C880,214 879,190 886,166Z" />
              <text x="1023" y="211">{warning ? "Open a present first!" : "Meet the agents"}</text>
              <g transform="translate(926,268) scale(2.35)">
                <FlameDrawing kind="hello" />
              </g>
            </Link>
            {REPOSITORIES.map(({ name, language }, index) => {
              const { x, y, tag } = PRESENTS[index];
              return (
                <g
                  key={name}
                  className={`present ${selected === name ? "open" : closed === name ? "closed" : ""}`}
                  transform={`translate(${x},${y})`}
                  role="button"
                  tabIndex={0}
                  aria-pressed={selected === name}
                  aria-label={`Select the ${language} repository ${name}`}
                  onClick={() => toggle(name)}
                  onPointerLeave={() => setClosed(undefined)}
                  onBlur={() => setClosed(undefined)}
                  onKeyDown={(event) => {
                    if (event.key !== "Enter" && event.key !== " ") return;
                    event.preventDefault();
                    toggle(name);
                  }}
                >
                  <path className="target" d="M-6,-44 L156,-44 L156,96 L106,118 L-2,102Z" />
                  <image href="/doodle/present.webp" x="-20" y="-20" width="190" height="150" />
                  <ellipse className="shine" cx="76" cy="0" rx="80" ry="52" fill="url(#warm)" />
                  <image className="lid" href="/doodle/lid.webp" x="-20" y="-60" width="190" height="120" />
                  {SPARKS.map(([left, top]) => (
                    <path
                      key={left}
                      className="spark"
                      transform={`translate(${left},${top})`}
                      d="M0,-11 L3,-3 L11,0 L3,3 L0,11 L-3,3 L-11,0 L-3,-3Z"
                    />
                  ))}
                  <g transform={`translate(${tag},-112)`}>
                    <g className="tag">
                      <path d="M-150,-36 L148,-38 C155,-12 154,14 149,36 L16,37 L0,52 L-16,37 L-149,38 C-156,12 -155,-12 -150,-36Z" />
                      <text y="-2">{name}</text>
                      <text y="23" className="about">
                        {selected === name ? `${language} · Selected` : `${language} repository`}
                      </text>
                    </g>
                  </g>
                </g>
              );
            })}
            {/* Drawn last, so a label is never hidden behind another stocking. */}
            {VIEWS.map((view, index) => (
              <g key={view.href} className="label" transform={`translate(${STOCKINGS[index]},740)`} aria-hidden="true">
                <g className="card">
                  <path d="M-12,2 L0,-14 L12,2 L184,0 C194,30 193,62 185,88 L-184,90 C-193,60 -192,30 -185,1Z" />
                  <text y="40">{index + 1}. {view.name}</text>
                  <text y="70" className="about">
                    {view.about}
                  </text>
                </g>
              </g>
            ))}
          </svg>
        </div>
      </div>
      {children}
      <ul className="views">
        {VIEWS.map((view) => (
          <li key={view.href}>
            <Link href={link(view.href)}>{view.name}</Link>
          </li>
        ))}
        <li><Link href={link("/agents")} onClick={needsRepository}>Meet the Agents</Link></li>
      </ul>
      <p className="warning" role="status">{warning && "Open a present to select a repository first."}</p>
    </>
  );
}
