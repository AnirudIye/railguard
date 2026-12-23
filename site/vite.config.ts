import { readFileSync } from "node:fs";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";
import { height, type Day } from "./src/height";

type Run = { day: number; rows: string[][] };

const read = (file: string) => JSON.parse(readFileSync(new URL(`./src/${file}`, import.meta.url), "utf8"));

/** The days that the chart names, with where each label sits. */
const STOPS: [number, string, string][] = [
  [100, "The new fraud starts", "below"], [110, "The monitor raises a finding", "right"],
  [116, "A second model starts in shadow", "left"], [120, "The second model decides", "under"], [127, "", ""],
];

/** The chart: one route per model, and a dashed stretch where there are no reports yet. */
const route = (days: Day[]) => {
  const x = (day: number) => day - days[0].day + 0.5, y = (day: number) => ((1 - height(days, day)) * 100).toFixed(2);
  const seen = days.filter((d) => d.caught !== null), of = (m: number) => seen.filter((d) => d.model === m);
  const path = (ds: Day[], cls: string) => `<path class="${cls}" d="M${ds.map(({ day }) => `${x(day)} ${y(day)}`).join("L")}"/>`;
  const svg = (cls: string) => `<svg class="${cls}" viewBox="0 0 ${days.length} 100" preserveAspectRatio="none">${path([of(1).at(-1)!, of(2)[0]], "wait")}${path(of(1), "m1")}${path(of(2), "m2")}</svg>`;
  const at = (day: number) => `style="left:${(x(day) / days.length) * 100}%;top:${y(day)}%"`;
  const stops = STOPS.map(([day, text, side]) =>
    `<i class="stop ${side}" ${at(day)}>${text && `<span><b>Day ${day}</b>${text}</span>`}</i>`);
  return `${svg("dim")}${svg("lit")}${stops.join("")}<i class="train" ${at(days.at(-1)!.day)}></i>`;
};

/** Writes the board, the chart and its table into the page, so all three are there without JavaScript. */
const fill = (): Plugin => ({
  name: "fill",
  transformIndexHtml: {
    order: "pre",
    handler(html) {
      const { days } = read("drift.json") as { days: Day[] };
      const [run] = (read("board.json") as { runs: Run[] }).runs;
      const board = run.rows.map((cells) => `<tr role="row" class="still">${cells.map((c) => `<td role="cell"><span class="plate">${c}</span></td>`).join("")}</tr>`);
      const table = days.map(({ day, model, caught, reported }) =>
        `<tr><th scope="row">${day}</th><td>${model === 1 ? "first" : "second"}</td><td>${caught === null ? "no reports yet" : `${(caught * 100).toFixed(1)}%`}</td><td>${reported}</td></tr>`);
      return html.replace("<!--board:when-->", `Day ${run.day}, ${run.rows[0][0].slice(0, 5)}`).replace("<!--board:rows-->", board.join("\n"))
        .replace("<!--drift:route-->", route(days)).replace("<!--drift:rows-->", table.join("\n"));
    },
  },
});

export default defineConfig({
  base: "./",
  plugins: [react(), fill()],
  server: { port: 5173, strictPort: true, host: "127.0.0.1" },
});
