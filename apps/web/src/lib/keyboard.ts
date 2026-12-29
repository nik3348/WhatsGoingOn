/**
 * How much of the page's height the on-screen keyboard covers.
 *
 * iPhones lay the keyboard over the page instead of resizing it, so anything
 * at the bottom needs lifting by this much. Pinch zoom also shrinks the
 * visible part, but is not a keyboard.
 */
export function keyboardInset(
  layoutHeight: number,
  viewport: { height: number; offsetTop: number; scale: number },
): number {
  if (viewport.scale > 1.01) return 0
  return Math.max(0, layoutHeight - viewport.height - viewport.offsetTop)
}
