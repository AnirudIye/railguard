import type { ReactNode } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { Approve } from "./Approve";
import { Board } from "./Board";
import { Drift } from "./Drift";
import { film } from "./film";
import { Tracks } from "./Tracks";

const byId = (id: string) => document.getElementById(id) as HTMLElement;
// At once, so that the page has its full height by the time a link goes straight to a later section.
const mount = (id: string, node: ReactNode) => flushSync(() => createRoot(byId(id)).render(node));

const gl = document.createElement("canvas").getContext("webgl2");
gl?.getExtension("WEBGL_lose_context")?.loseContext();
const tracks = gl && createRoot(byId("tracks"));
if (!tracks) byId("tracks").style.backgroundImage = "var(--still)";

film(document.querySelector(".hero") as HTMLElement, tracks && ((move) => tracks.render(<Tracks move={move} />)));
byId("when").replaceChildren(); // the board writes its own
mount("rows", <Board when={byId("when")} next={byId("next")} />);
mount("story", <Drift route={byId("route")} slider={byId("slider")} />);
mount("approve", <Approve gate={byId("gate")} />);

// The section list marks the stop you're at: the last one whose section has reached the top third.
const stops = [...document.querySelectorAll<HTMLAnchorElement>(".line a")];
const here = () => {
  const at = stops.findLast((a) => byId(a.hash.slice(1)).getBoundingClientRect().top < innerHeight / 3);
  for (const a of stops) a === at ? a.setAttribute("aria-current", "location") : a.removeAttribute("aria-current");
};
const watch = new IntersectionObserver(here, { rootMargin: "-33% 0px -66% 0px" });
document.querySelectorAll("section").forEach((s) => watch.observe(s));
