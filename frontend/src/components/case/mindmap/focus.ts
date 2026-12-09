"use client";

import * as React from "react";

/**
 * What is in focus on the map right now (hovered, selected, searched).
 *
 * This lives in context rather than in the node and edge objects on purpose: the canvas re-measures every
 * node whose object is replaced, which briefly makes cards unclickable. Keeping the objects steady while the
 * pointer moves keeps hovering and clicking reliable.
 */
export interface MapFocus {
  /** The hovered record, else the selected one. */
  focusId: string | null;
  selectedId: string | null;
  /** The focused record and the records it connects to. */
  litSet: Set<string> | null;
  /** Records matching the search box. */
  matches: Set<string> | null;
}

export const EMPTY_FOCUS: MapFocus = { focusId: null, selectedId: null, litSet: null, matches: null };

export const MapFocusContext = React.createContext<MapFocus>(EMPTY_FOCUS);

export function useMapFocus(): MapFocus {
  return React.useContext(MapFocusContext);
}
