import { useEffect, useRef } from "react";
import { AlertTriangle, RotateCcw, X } from "lucide-react";
import { useT } from "../lib/i18n";

export type ConfirmVariant = "danger" | "warning";

export interface ConfirmModalProps {
  open: boolean;
  title: string;
  subject?: string;
  description?: string;
  details: string[];
  warningNote?: string;
  confirmLabel: string;
  cancelLabel?: string;
  variant?: ConfirmVariant;
  icon?: "alert" | "reverse";
  isPending?: boolean;
  onConfirm: () => void;
  onClose: () => void;
}

export function ConfirmModal({
  open,
  title,
  subject,
  description,
  details,
  warningNote,
  confirmLabel,
  cancelLabel,
  variant = "danger",
  icon = "alert",
  isPending = false,
  onConfirm,
  onClose,
}: ConfirmModalProps) {
  const { t } = useT();
  const dialogRef = useRef<HTMLDivElement>(null);
  const cancelBtnRef = useRef<HTMLButtonElement>(null);
  const onCloseRef = useRef(onClose);
  const isPendingRef = useRef(isPending);
  const confirmLockRef = useRef(false);

  useEffect(() => {
    onCloseRef.current = onClose;
    isPendingRef.current = isPending;
  }, [onClose, isPending]);

  useEffect(() => {
    if (!open || !isPending) {
      confirmLockRef.current = false;
    }
  }, [open, isPending]);

  useEffect(() => {
    if (!open) return;
    cancelBtnRef.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation();
        if (!isPendingRef.current) onCloseRef.current();
        return;
      }
      if (e.key === "Tab" && dialogRef.current) {
        const focusables = dialogRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        );
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const active = document.activeElement as HTMLElement | null;
        if (e.shiftKey) {
          if (!active || active === first || !dialogRef.current.contains(active)) {
            e.preventDefault();
            last.focus();
          }
        } else if (!active || active === last || !dialogRef.current.contains(active)) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [open]);

  if (!open) return null;

  const handleConfirmClick = () => {
    if (isPendingRef.current || confirmLockRef.current) return;
    confirmLockRef.current = true;
    try {
      const result = onConfirm() as unknown;
      if (result && typeof (result as Promise<unknown>).finally === "function") {
        (result as Promise<unknown>).finally(() => {
          confirmLockRef.current = false;
        });
      } else {
        requestAnimationFrame(() => {
          if (!isPendingRef.current) {
            confirmLockRef.current = false;
          }
        });
      }
    } catch {
      confirmLockRef.current = false;
    }
  };

  const isDanger = variant === "danger";
  const IconComp = icon === "reverse" ? RotateCcw : AlertTriangle;

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-stone-950/55 p-4 backdrop-blur-[1px]"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !isPending) onClose();
      }}
    >
      <div
        ref={dialogRef}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-modal-title"
        className="flex max-h-[90vh] w-full max-w-lg flex-col overflow-hidden rounded-xl border border-stone-200 bg-white shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3 border-b border-stone-200 px-5 py-4">
          <div className="flex items-center gap-3">
            <div
              className={`grid h-9 w-9 shrink-0 place-items-center rounded-full ${
                isDanger
                  ? "bg-red-50 text-red-600"
                  : "bg-amber-50 text-amber-600"
              }`}
            >
              <IconComp className="h-4 w-4" />
            </div>
            <h2
              id="confirm-modal-title"
              className="text-base font-semibold text-stone-900"
            >
              {title}
            </h2>
          </div>
          <button
            type="button"
            onClick={() => {
              if (!isPending) onClose();
            }}
            disabled={isPending}
            aria-label={t("common.close")}
            className="rounded-lg border border-stone-200 p-1.5 text-stone-500 transition hover:bg-stone-100 hover:text-stone-800 disabled:opacity-50"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-3.5 overflow-y-auto px-5 py-4 text-sm text-stone-700">
          {subject && (
            <div className="rounded-lg border border-stone-200 bg-stone-50 px-3.5 py-2 font-semibold break-words text-stone-900">
              {subject}
            </div>
          )}

          {description && <p className="leading-relaxed">{description}</p>}

          {details.length > 0 && (
            <div className="space-y-1.5">
              <div className="text-xs font-semibold tracking-wide text-stone-500 uppercase">
                {t("confirm.whatHappens")}
              </div>
              <ul className="space-y-1.5 pl-4 text-xs leading-relaxed text-stone-600 list-disc">
                {details.map((line, idx) => (
                  <li key={idx}>{line}</li>
                ))}
              </ul>
            </div>
          )}

          {warningNote && (
            <div
              className={`rounded-lg border px-3.5 py-2.5 text-xs font-medium ${
                isDanger
                  ? "border-red-200 bg-red-50/80 text-red-800"
                  : "border-amber-200 bg-amber-50/80 text-amber-900"
              }`}
            >
              {warningNote}
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-stone-200 bg-stone-50/70 px-5 py-3.5">
          <button
            ref={cancelBtnRef}
            type="button"
            onClick={onClose}
            disabled={isPending}
            className="rounded-lg border border-stone-300 bg-white px-4 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-100 disabled:opacity-50"
          >
            {cancelLabel ?? t("common.cancel")}
          </button>
          <button
            type="button"
            onClick={handleConfirmClick}
            disabled={isPending}
            className={`rounded-lg px-4 py-2 text-xs font-semibold text-white transition disabled:opacity-50 ${
              isDanger
                ? "bg-red-600 hover:bg-red-700"
                : "bg-amber-600 hover:bg-amber-700"
            }`}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
