import { useReducedMotion } from "motion/react";
import FloatingLines from "./reactbits/FloatingLines";

const COLORS = ["#826897", "#dba29e", "#f4c99e"];

/** Tracks crossing outside the station. They shift slowly, and rest off screen, with reduced motion, and when the hero's button says so. */
export const Tracks = ({ move }: { move: boolean }) => (
  <FloatingLines linesGradient={COLORS} lineCount={[4, 7, 5]} lineDistance={[8, 5, 8]} amplitude={0.5} topWavePosition={{ y: 0.1 }} middleWavePosition={{ y: -0.62, rotate: 0.12 }} bottomWavePosition={{ x: 2.6, y: -0.8 }} lineWidth={3} glow={0}
    depthOfField={0} animationSpeed={move ? 0.2 : 0} intro={!useReducedMotion()} interactive={false} parallax={false} clickSwirl={false} mixBlendMode="normal" />
);
