import { Extension } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";

/**
 * Keeps a range visibly highlighted while focus is elsewhere (e.g. in the
 * "Change this…" box or while a suggestion is shown), and maps it through edits.
 */
export const selectionLockKey = new PluginKey<{ from: number; to: number } | null>("selectionLock");

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    selectionLock: {
      lockRange: (from: number, to: number) => ReturnType;
      unlockRange: () => ReturnType;
    };
  }
}

export const SelectionLock = Extension.create({
  name: "selectionLock",

  addCommands() {
    return {
      lockRange:
        (from: number, to: number) =>
        ({ tr, dispatch }) => {
          if (dispatch) tr.setMeta(selectionLockKey, { from, to });
          return true;
        },
      unlockRange:
        () =>
        ({ tr, dispatch }) => {
          if (dispatch) tr.setMeta(selectionLockKey, null);
          return true;
        },
    };
  },

  addProseMirrorPlugins() {
    return [
      new Plugin<{ from: number; to: number } | null>({
        key: selectionLockKey,
        state: {
          init: () => null,
          apply(tr, value) {
            const meta = tr.getMeta(selectionLockKey);
            if (meta !== undefined) return meta;
            if (!value) return value;
            const from = tr.mapping.map(value.from);
            const to = tr.mapping.map(value.to);
            return from < to ? { from, to } : null;
          },
        },
        props: {
          decorations(state) {
            const range = selectionLockKey.getState(state);
            if (!range) return null;
            return DecorationSet.create(state.doc, [
              Decoration.inline(range.from, range.to, { class: "cs-locked-selection" }),
            ]);
          },
        },
      }),
    ];
  },
});
