/** Where the way back of a screen ends: on the one screen, or on the page with the details. */
export const DETAILS = "#details";
let hash = "";
export const setHome = (next: "" | typeof DETAILS) => {
  hash = next;
};
export const homeAddress = () => location.pathname + location.search + hash;
