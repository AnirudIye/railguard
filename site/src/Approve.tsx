import { useEffect, useState } from "react";
import SlideCommit from "./reactbits/SlideCommit";

// The workbench's own replies, from make demo-m5.
const PEOPLE = {
  developer: { as: "anirud.dev", reply: "cannot approve: anirud.dev developed this version; approval must be independent (spec 10.1)" },
  validator: { as: "anirud.validator", reply: "approved fraud_gbm v1; revalidate by sim-day 175" },
};
type Who = keyof typeof PEOPLE;

/** The width inside the panel, where the slider has to fit on a small phone. */
const room = (panel: Element) => panel.clientWidth - 2 * parseFloat(getComputedStyle(panel).paddingLeft);

/** The approval slider. An approval by someone else clears the line for the steps after it. */
export function Approve({ gate }: { gate: HTMLElement }) {
  const [who, setWho] = useState<Who>("developer");
  const [tried, setTried] = useState<Who | null>(null);
  const panel = gate.querySelector(".try")!, fit = () => Math.min(280, room(panel));
  const [width, setWidth] = useState(fit);
  useEffect(() => { const sizes = new ResizeObserver(() => setWidth(fit())); sizes.observe(panel); return () => sizes.disconnect(); }, []);
  useEffect(() => { gate.toggleAttribute("data-clear", tried === "validator"); }, [gate, tried]);
  const approve = () => {
    setTried(who);
    if (who === "developer") throw new Error("refused");
  };
  return (
    <>
      <fieldset className="who">
        <legend>Try to approve the first model. You are</legend>
        {(Object.keys(PEOPLE) as Who[]).map((w) => (
          <label key={w}><input type="radio" name="who" checked={who === w} onChange={() => { setWho(w); setTried(null); }} />the {w}</label>
        ))}
      </fieldset>
      <SlideCommit key={who} label="Slide to approve" doneLabel="Approved" errorLabel="Refused" onConfirm={approve} holdMs={0} radius={6} width={width}
        trackColor="#403d6e" handleColor="#f4c99e" successColor="#ffffff" dangerColor="#dba29e" />
      <pre className="term reply" aria-live="polite"><code>
        <span>$ rg-wb --as {PEOPLE[who].as} approve fraud_gbm 1 --conditions "..."</span>
        {tried && <b>{PEOPLE[tried].reply}</b>}
      </code></pre>
    </>
  );
}
