import { useRef, type InputHTMLAttributes } from "react";
import { normalizeDecimalInput } from "../lib/format";

interface DecimalInputProps
  extends Omit<
    InputHTMLAttributes<HTMLInputElement>,
    "type" | "value" | "onChange"
  > {
  value: string;
  onValueChange: (value: string) => void;
  allowNegative?: boolean;
}

export function DecimalInput({
  value,
  onValueChange,
  allowNegative = false,
  ...rest
}: DecimalInputProps) {
  const inputRef = useRef<HTMLInputElement>(null);

  return (
    <input
      {...rest}
      ref={inputRef}
      type="text"
      inputMode="decimal"
      autoComplete="off"
      value={value}
      onChange={(e) => {
        const raw = e.target.value;
        const selStart = e.target.selectionStart;
        const next = normalizeDecimalInput(raw, allowNegative);
        if (next !== null) {
          onValueChange(next);
          if (raw !== next && selStart !== null) {
            const prefix = raw.slice(0, selStart);
            const normPrefix = normalizeDecimalInput(prefix, allowNegative);
            const nextPos =
              normPrefix !== null
                ? normPrefix.length
                : Math.min(selStart, next.length);
            requestAnimationFrame(() => {
              const el = inputRef.current;
              if (el && document.activeElement === el) {
                el.setSelectionRange(nextPos, nextPos);
              }
            });
          }
          return;
        }
        // Unstick corrupted/non-decimal values (e.g. "NaN" or "1e+21") when the user deletes or edits
        if (
          value !== "" &&
          normalizeDecimalInput(value, allowNegative) === null &&
          raw.length < value.length
        ) {
          onValueChange("");
        }
      }}
    />
  );
}
