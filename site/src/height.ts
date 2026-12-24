export type Day = { day: number; model: number; caught: number | null; reported: number };

/** The chart's height on a day, from 0 to 1. A day without reports lies on the dashed stretch between its neighbours. */
export const height = (days: Day[], day: number): number => {
  const a = days.findLast((d) => d.day <= day && d.caught !== null)!, b = days.find((d) => d.day >= day && d.caught !== null)!;
  return a === b ? a.caught! : a.caught! + ((b.caught! - a.caught!) * (day - a.day)) / (b.day - a.day);
};
