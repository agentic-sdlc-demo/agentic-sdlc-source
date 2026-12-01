"use client";

import { type KeyboardEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";

import { CheckIcon, ChevronDownIcon } from "@/components/Icons";

export type SelectOption = {
  value: string;
  label: string;
  description?: string;
  badge?: string;
};

export function SelectMenu({
  id,
  value,
  options,
  onChange,
  icon,
  placeholder = "Select an option",
  disabled = false,
}: {
  id?: string;
  value: string;
  options: SelectOption[];
  onChange: (value: string) => void;
  icon?: ReactNode;
  placeholder?: string;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [highlighted, setHighlighted] = useState(0);
  const wrapRef = useRef<HTMLDivElement>(null);
  const listId = useId();

  const selectedIndex = options.findIndex((o) => o.value === value);
  const selected = selectedIndex >= 0 ? options[selectedIndex] : null;

  useEffect(() => {
    if (!open) return;
    setHighlighted(selectedIndex >= 0 ? selectedIndex : 0);
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [open, selectedIndex]);

  const selectAt = (index: number) => {
    const opt = options[index];
    if (!opt) return;
    onChange(opt.value);
    setOpen(false);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLButtonElement>) => {
    if (disabled) return;
    if (e.key === "Escape") {
      setOpen(false);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (!open) {
        setOpen(true);
      } else if (options.length) {
        setHighlighted((h) => (h + 1) % options.length);
      }
      return;
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      if (!open) {
        setOpen(true);
      } else if (options.length) {
        setHighlighted((h) => (h - 1 + options.length) % options.length);
      }
      return;
    }
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      if (!open) setOpen(true);
      else selectAt(highlighted);
    }
  };

  return (
    <div className={`custom-select ${open ? "open" : ""}`} ref={wrapRef}>
      <button
        id={id}
        type="button"
        className="custom-select-trigger"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listId}
        disabled={disabled || !options.length}
        onClick={() => setOpen((v) => !v)}
        onKeyDown={onKeyDown}
      >
        {icon && <span className="custom-select-icon">{icon}</span>}
        <span className={`custom-select-value ${selected ? "" : "placeholder"}`}>
          {selected ? selected.label : placeholder}
        </span>
        {selected?.badge && <span className="custom-select-badge">{selected.badge}</span>}
        <span className={`custom-select-chevron ${open ? "open" : ""}`}>
          <ChevronDownIcon size={14} />
        </span>
      </button>

      {open && options.length > 0 && (
        <ul id={listId} className="custom-select-menu" role="listbox">
          {options.map((opt, idx) => {
            const isSelected = opt.value === value;
            const isHighlighted = idx === highlighted;
            return (
              <li
                key={opt.value}
                role="option"
                aria-selected={isSelected}
                className={`custom-select-option ${isSelected ? "selected" : ""} ${isHighlighted ? "highlighted" : ""}`}
                onMouseEnter={() => setHighlighted(idx)}
                onMouseDown={(e) => {
                  e.preventDefault();
                  selectAt(idx);
                }}
              >
                {icon && <span className="custom-select-opt-icon">{icon}</span>}
                <span className="custom-select-opt-body">
                  <span className="custom-select-opt-head">
                    <strong>{opt.label}</strong>
                    {opt.badge && <span className="custom-select-opt-badge">{opt.badge}</span>}
                  </span>
                  {opt.description && <small>{opt.description}</small>}
                </span>
                {isSelected && (
                  <span className="custom-select-check">
                    <CheckIcon size={15} />
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
