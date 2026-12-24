import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { days } from "./drift.json";
import { height } from "./height";
import SplitFlapText from "./reactbits/SplitFlapText";
import WakeSlider from "./reactbits/WakeSlider";

const FIRST = days[0].day;
const LAST = days[days.length - 1].day;

const STAGES = [
  { from: 85, flap: "V1 LIVE", text: "With the first model, the scorer catches nearly all of the fraud that people report." },
  { from: 100, flap: "NEW FRAUD", text: "Two new mule rings start. The figure covers payments that are 7 to 13 days old, so it takes a week to show them." },
  { from: 107, flap: "CATCHING LESS", text: "The first of the new payments are old enough to measure now, and the share that's caught starts to fall." },
  { from: 110, flap: "FINDING RAISED", text: "The monitor opens a finding of high severity and asks for a new model, which has to wait for enough fraud reports." },
  { from: 116, flap: "V2 IN SHADOW", text: "A second model has been trained and has passed validation with two warnings. It scores every payment and decides none." },
  { from: 120, flap: "V2 LIVE", text: "The second model decides now. None of its payments is old enough to measure yet." },
  { from: 127, flap: "V2 LIVE", text: "Its payments are old enough to measure now, and nearly all of the reported fraud is caught." },
];
const stageOn = (day: number) => STAGES.findLast((s) => s.from <= day)!;
const percent = (v: number) => `${Math.round(v * 100)}%`;
const say = (day: number) => {
  const { caught } = days[day - FIRST];
  return `Day ${day}: ${caught === null ? "too recent to measure" : `${percent(caught)} of reported fraud caught`}. ${stageOn(day).flap.toLowerCase()}`;
};

export function Drift({ route, slider }: { route: HTMLElement; slider: HTMLElement }) {
  const [day, setDay] = useState(LAST);
  const [hover, setHover] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const shown = playing ? day : (hover ?? day);
  const { caught, reported } = days[shown - FIRST];
  const stage = stageOn(shown);

  useEffect(() => {
    const x = (shown - FIRST + 0.5) / days.length;
    route.querySelector<HTMLElement>(".lit")!.style.clipPath = `inset(-1rem ${(1 - x) * 100}% -1rem -100vw)`;
    const train = route.querySelector<HTMLElement>(".train")!;
    train.style.left = `${x * 100}%`;
    train.style.top = `${(1 - height(days, shown)) * 100}%`;
  }, [route, shown]);

  // A day takes 0.12 s, and a day on which something happens long enough to read about it.
  useEffect(() => {
    if (!playing) return;
    if (day === LAST) return setPlaying(false);
    const timer = setTimeout(() => setDay(day + 1), STAGES.some((s) => s.from === day) ? 2200 : 120);
    return () => clearTimeout(timer);
  }, [playing, day]);

  useEffect(() => {
    let dragging = false;
    const at = (e: PointerEvent) => {
      const box = route.getBoundingClientRect();
      return FIRST + Math.min(days.length - 1, Math.max(0, Math.floor(((e.clientX - box.left) / box.width) * days.length)));
    };
    const pick = (e: PointerEvent) => { setPlaying(false); setDay(at(e)); };
    const down = (e: PointerEvent) => { if (e.button === 0) { dragging = true; route.setPointerCapture(e.pointerId); pick(e); } };
    const move = (e: PointerEvent) => { if (dragging) pick(e); if (e.pointerType === "mouse") setHover(at(e)); };
    const up = () => { dragging = false; };
    const leave = () => setHover(null);
    const on = { pointerdown: down, pointermove: move, pointerup: up, pointercancel: up, pointerleave: leave };
    for (const [type, f] of Object.entries(on)) route.addEventListener(type, f as EventListener);
    return () => { for (const [type, f] of Object.entries(on)) route.removeEventListener(type, f as EventListener); };
  }, [route]);

  return (
    <div className="now">
      <div className="reading">
        <p className={caught === null ? "figure none" : "figure"}>{caught === null ? "too recent to measure" : percent(caught)}</p>
        <p>{caught === null ? `on day ${shown}` : `of ${reported} reported payments caught, on day ${shown}`}</p>
      </div>
      <div className="stage">
        <SplitFlapText text={stage.flap} padTo={14} intro={false} loop={false} flipsPerChar={3} flipDuration={0.07} stagger={0.02}
          tileColor="#403d6e" textColor="#f4c99e" tileRadius={2} gap={2} fontSize="min(2.4rem, (100cqw - 27px) / 12.7)" />
        <p>{stage.text}</p>
        <button type="button" className="btn" onClick={() => { if (!playing && day === LAST) setDay(FIRST); setPlaying(!playing); }}>
          {playing ? "Pause" : day === LAST || day === FIRST ? "Play the 46 days" : "Play on from here"}
        </button>
      </div>
      {createPortal(
        <WakeSlider value={day} min={FIRST} max={LAST} bars={days.length} height={48} restHeight={8} gap={2} glide={0.18}
          fillColor="#f4c99e" trackColor="#403d6e" crestColor="#ffffff" ariaLabel="Simulated day" formatValue={say}
          onChange={(d) => { setPlaying(false); setDay(d); }} />,
        slider,
      )}
    </div>
  );
}
