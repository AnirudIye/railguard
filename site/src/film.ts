/**
 * What moves by itself: the hero's film and the lines behind the board. One button stops and starts both.
 * The film stays a still picture until the page has loaded, and rests while it's off screen.
 * For visitors who've asked for less motion or less data, it plays only when they press the button.
 */
export const film = (hero: HTMLElement, lines: ((move: boolean) => void) | null) => {
  const video = hero.querySelector("video") as HTMLVideoElement, button = hero.querySelector("button") as HTMLButtonElement;
  const { connection } = navigator as { connection?: { saveData?: boolean } };
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let wanted = !connection?.saveData && !calm, seen = true;
  const show = () => {
    button.ariaLabel = wanted ? "Pause the animation" : "Play the animation";
    button.toggleAttribute("data-playing", wanted);
    lines?.(wanted);
  };
  const go = async () => {
    show();
    if (!wanted || !seen) return video.pause();
    try {
      await video.play();
      video.classList.add("on");
    } catch (e) {
      if ((e as DOMException).name === "NotAllowedError") { wanted = false; show(); } // as in a phone's low-power mode
    }
  };
  // No film, or one that breaks partway: the picture shows, and the button is there only if it can still stop the lines.
  const lost = () => { video.classList.remove("on"); button.hidden = !lines || calm; };
  button.hidden = false;
  video.onerror = (video.lastElementChild as HTMLSourceElement).onerror = lost;
  button.onclick = () => { wanted = !wanted; go(); };
  new IntersectionObserver(([e]) => { seen = e.isIntersecting; if (document.readyState === "complete") go(); }).observe(video);
  if (document.readyState === "complete") go(); else { show(); addEventListener("load", go, { once: true }); }
};
