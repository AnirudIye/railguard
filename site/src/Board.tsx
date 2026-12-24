import { useInView, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { runs } from "./board.json";
import SplitFlapText from "./reactbits/SplitFlapText";

const ROWS = runs[0].rows.length;
// A decision's colour repeats its word: allowed ones stay in the background, blocked ones are brightest.
const TILE: Record<string, [string, string]> = { "": ["#23284f", "#dba29e"], ALLOW: ["#23284f", "#dba29e"], HOLD: ["#f4c99e", "#23284f"], BLOCK: ["#ffffff", "#23284f"] };
const flap = { loop: false, intro: false, flipsPerChar: 2, flipDuration: 0.06, stagger: 0.012, gap: 2, tileRadius: 2, fontSize: "var(--f)" };

const title = ({ day, rows }: (typeof runs)[number]) => `Day ${day}, ${rows[0][0].slice(0, 5)}`;

export function Board({ when, next }: { when: HTMLElement; next: HTMLElement }) {
  const still = !!useReducedMotion();
  const seen = useInView(useRef(when.closest(".board")), { once: true, margin: "0px 0px -35% 0px" });
  const [at, setAt] = useState(0);
  const [landed, setLanded] = useState(still ? ROWS : 0); // the rows that show their decision
  const run = runs[at % runs.length];
  const plate = at ? "plate turn" : "plate"; // the first names are on the board already

  useEffect(() => {
    if (!seen || landed === ROWS) return;
    const timer = setTimeout(() => setLanded(landed + 1), landed ? 110 : 700);
    return () => clearTimeout(timer);
  }, [seen, landed]);

  return (
    <>
      {run.rows.map(([time, from, to, amount, decision, why], i) => {
        const word = i < landed ? decision : "";
        const [tileColor, textColor] = TILE[word];
        return (
          <tr role="row" key={i}>
            <td role="cell"><SplitFlapText {...flap} text={time} padTo={8} tileColor="#23284f" textColor="#f4c99e" /></td>
            <td role="cell"><span className={plate} key={from}>{from}</span></td>
            <td role="cell"><span className={plate} key={to}>{to}</span></td>
            <td role="cell"><SplitFlapText {...flap} text={amount} padTo={10} align="right" tileColor="#23284f" textColor="#f4c99e" /></td>
            <td role="cell"><SplitFlapText {...flap} text={word} padTo={5} tileColor={tileColor} textColor={textColor} />{!word && <span className="sr">{decision}</span>}</td>
            <td role="cell"><span className="plate turn" key={word && why}>{word && why.split(/(?=: )/).map((s, j) => (j ? <span className="wide" key={s}>{s}</span> : s))}</span></td>
          </tr>
        );
      })}
      {createPortal(title(run), when)}
      {createPortal(
        <>
          <button type="button" className="btn" onClick={() => { setAt(at + 1); setLanded(still ? ROWS : 0); }}>Show the next run</button>
          <span className="sr" role="status">{landed === ROWS && at > 0 && `The board now shows ${title(run)}`}</span>
        </>,
        next,
      )}
    </>
  );
}
