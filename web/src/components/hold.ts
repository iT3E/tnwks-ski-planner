import { Component } from "react";

type Mark = { el: Element; top: number; scroller: Element } | null;
const TEXT = "li, p, h2, h3, button, label";

/**
 * Holds the page in its place when something comes in above what a person reads. Most
 * browsers do this by themselves. For the others this looks at the text in the middle
 * before the change, and scrolls by as much as it moved. Only when "on" is a new value.
 */
export class Hold extends Component<{ on: unknown }> {
  override getSnapshotBeforeUpdate(before: { on: unknown }): Mark {
    if (before.on === this.props.on || CSS.supports("overflow-anchor", "auto")) return null;
    const main = document.querySelector("main");
    if (!main) return null;
    // The column scrolls on a desk, or else the page.
    const own = getComputedStyle(main).overflowY === "auto";
    const scroller = own ? main : document.scrollingElement;
    if (!scroller?.scrollTop) return null;
    const { left, width } = main.getBoundingClientRect();
    for (const part of [0.5, 0.45, 0.55, 0.4, 0.6, 0.3, 0.7]) {
      const at = document.elementFromPoint(left + width / 2, innerHeight * part);
      const el = at?.closest(TEXT);
      if (el && main.contains(el)) return { el, top: el.getBoundingClientRect().top, scroller };
    }
    return null;
  }
  override componentDidUpdate(_props: unknown, _state: unknown, mark: Mark) {
    if (!mark?.el.isConnected) return;
    const moved = mark.el.getBoundingClientRect().top - mark.top;
    if (moved) mark.scroller.scrollBy(0, moved);
  }
  override render() {
    return null;
  }
}
