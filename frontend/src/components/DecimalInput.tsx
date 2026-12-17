import type { InputHTMLAttributes } from "react";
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
  return (
    <input
      {...rest}
      type="text"
      inputMode="decimal"
      autoComplete="off"
      value={value}
      onChange={(e) => {
        const next = normalizeDecimalInput(e.target.value, allowNegative);
        if (next !== null) {
          onValueChange(next);
        }
      }}
    />
  );
}
