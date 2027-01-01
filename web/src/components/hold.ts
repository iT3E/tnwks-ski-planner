import { Component } from "react";

type Marks = { marks: { el: Element; top: number }[]; scroller: Element } | null;
const TEXT = "li, p, h2, h3, button, label";

/**
 * Holds the page in its place when something comes in above what a person reads. Most
 * browsers do this by themselves. For the others this looks at the text in the middle
 * before the change, and scrolls by as much as it moved. The text can go away in the same
 * change, or the pick is not there yet, so it takes more than one, and whole parts of the
 * page too. Only when "on" is a new value.
 */
export class Hold extends Component<{ on: unknown }> {
  override getSnapshotBeforeUpdate(before: { on: unknown }): Marks {
    if (before.on === this.props.on || CSS.supports("overflow-anchor", "auto")) return null;
    const main = document.querySelector("main");
    if (!main) return null;
    // The column scrolls on a desk, or else the page.
    const own = getComputedStyle(main).overflowY === "auto";
    const scroller = own ? main : document.scrollingElement;
    if (!scroller?.scrollTop) return null;
    const { left, width } = main.getBoundingClientRect();
    const found = [0.5, 0.45, 0.55, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8].flatMap((part) => {
      const at = document.elementFromPoint(left + width / 2, innerHeight * part);
      const text = at?.closest(TEXT);
      return text && main.contains(text) ? [text] : [];
    });
    const middle = innerHeight / 2;
    const parts = [...main.children].filter((el) => {
      const { top, bottom } = el.getBoundingClientRect();
      return top <= middle && bottom > middle;
    });
    const marks = [...found, ...parts].map((el) => ({ el, top: el.getBoundingClientRect().top }));
    return { marks, scroller };
  }
  override componentDidUpdate(_props: unknown, _state: unknown, held: Marks) {
    const mark = held?.marks.find((m) => m.el.isConnected);
    if (!held || !mark) return;
    const moved = mark.el.getBoundingClientRect().top - mark.top;
    if (moved) held.scroller.scrollBy(0, moved);
  }
  override render() {
    return null;
  }
}
