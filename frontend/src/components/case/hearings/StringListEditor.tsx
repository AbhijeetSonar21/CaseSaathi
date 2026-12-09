"use client";

import * as React from "react";
import { Plus, X } from "lucide-react";
import { Button, Textarea } from "@/components/ui";

/** Editable list of short statements (court directions, follow-ups). Each line grows with its text. */
export function StringListEditor({
  items,
  onChange,
  addLabel = "Add another",
  placeholder,
  emptyHint,
  ariaLabel,
  max = 30,
}: {
  items: string[];
  onChange: (items: string[]) => void;
  addLabel?: string;
  placeholder?: string;
  emptyHint?: string;
  ariaLabel: string;
  max?: number;
}) {
  const refs = React.useRef<Record<number, HTMLTextAreaElement | null>>({});
  const [focusIndex, setFocusIndex] = React.useState<number | null>(null);

  React.useEffect(() => {
    if (focusIndex !== null) {
      refs.current[focusIndex]?.focus();
      setFocusIndex(null);
    }
  }, [focusIndex, items.length]);

  const update = (i: number, value: string) => onChange(items.map((x, idx) => (idx === i ? value : x)));
  const remove = (i: number) => onChange(items.filter((_, idx) => idx !== i));
  const add = () => {
    if (items.length >= max) return;
    onChange([...items, ""]);
    setFocusIndex(items.length);
  };

  return (
    <div className="space-y-2">
      {items.length === 0 && emptyHint && <p className="text-sm text-fg-subtle">{emptyHint}</p>}
      {items.map((item, i) => (
        <div key={i} className="flex items-start gap-1.5">
          <Textarea
            ref={(el) => {
              refs.current[i] = el;
            }}
            autoResize
            rows={1}
            maxRows={5}
            value={item}
            placeholder={placeholder}
            aria-label={`${ariaLabel} ${i + 1}`}
            onChange={(e) => update(i, e.target.value.replace(/\n/g, " "))}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.metaKey && !e.ctrlKey) {
                e.preventDefault();
                add();
              }
            }}
            className="min-h-9 py-1.5 text-base leading-snug"
          />
          <Button type="button" variant="ghost" size="icon-sm" onClick={() => remove(i)} aria-label={`Remove ${ariaLabel.toLowerCase()} ${i + 1}`} className="mt-0.5 text-fg-subtle">
            <X />
          </Button>
        </div>
      ))}
      <Button type="button" variant="ghost" size="sm" onClick={add} disabled={items.length >= max} className="-ml-2">
        <Plus /> {addLabel}
      </Button>
    </div>
  );
}
