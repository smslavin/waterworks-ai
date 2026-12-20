/** A verdict card is a summary. When a model packs its whole answer into the
 *  block (fieldworks-core#53), the card shows the first few points and a
 *  "Show all" control instead of the entire list (gh-112). */
export const POINTS_LIMIT = 6
export const POINTS_SHOWN = 4

export function visiblePoints(points: string[], showAll: boolean): string[] {
  if (showAll || points.length <= POINTS_LIMIT) return points
  return points.slice(0, POINTS_SHOWN)
}

export function hiddenPointCount(points: string[], showAll: boolean): number {
  return points.length - visiblePoints(points, showAll).length
}
