import { useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { Coffee, Download, Trash2, Upload } from "lucide-react";
import {
  useAppSettings,
  useDeleteLogo,
  useUpdateSettings,
  useUploadLogo,
} from "../lib/queries";
import { localizeErrorMessage } from "../lib/errors";
import { useT } from "../lib/i18n";
import { useUiStore } from "../store/uiStore";
import { ConfirmModal } from "../components/ConfirmModal";
import type { AppSettings, CurrencyPosition, LanguageCode } from "../types/api";

const MAX_LOGO_BYTES = 2 * 1024 * 1024;

export function SettingsPage() {
  const { data: settings } = useAppSettings();
  const settingsKey = settings
    ? `${settings.shop_name}|${settings.currency_symbol}|${settings.currency_name}|${settings.currency_position}|${settings.default_language}`
    : "default";
  return <SettingsForm key={settingsKey} settings={settings} />;
}

function SettingsForm({ settings }: { settings?: AppSettings }) {
  const { t, lang } = useT();
  const updateSettings = useUpdateSettings();
  const uploadLogo = useUploadLogo();
  const deleteLogo = useDeleteLogo();
  const pushToast = useUiStore((s) => s.pushToast);
  const logoInputRef = useRef<HTMLInputElement>(null);

  const [shopName, setShopName] = useState(settings?.shop_name ?? "Coffee Shop");
  const [currencySymbol, setCurrencySymbol] = useState(settings?.currency_symbol ?? "$");
  const [currencyName, setCurrencyName] = useState(settings?.currency_name ?? "USD");
  const [currencyPosition, setCurrencyPosition] = useState<CurrencyPosition>(
    settings?.currency_position ?? "prefix",
  );
  const [defaultLanguage, setDefaultLanguage] = useState<LanguageCode>(
    settings?.default_language ?? "uk",
  );

  const preview =
    currencyPosition === "suffix"
      ? `55.00 ${currencySymbol || "$"}`
      : `${currencySymbol || "$"}55.00`;

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const cleanedShop = shopName.trim();
    const cleanedSym = currencySymbol.trim();
    const cleanedCode = currencyName.trim();
    if (!cleanedShop || !cleanedSym || !cleanedCode) {
      pushToast(t("val.requiredFields"), "error");
      return;
    }
    try {
      await updateSettings.mutateAsync({
        shop_name: cleanedShop,
        currency_symbol: cleanedSym,
        currency_name: cleanedCode,
        currency_position: currencyPosition,
        default_language: defaultLanguage,
      });
      pushToast(t("toast.saved"), "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  };

  const handleLogoSelected = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (file.size > MAX_LOGO_BYTES) {
      pushToast(t("set.logoHint"), "error");
      return;
    }
    try {
      await uploadLogo.mutateAsync(file);
      pushToast(t("toast.logoSaved"), "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  };

  const [confirmRemoveLogo, setConfirmRemoveLogo] = useState(false);

  const handleConfirmRemoveLogo = async () => {
    try {
      await deleteLogo.mutateAsync();
      setConfirmRemoveLogo(false);
      pushToast(t("toast.logoRemoved"), "success");
    } catch (err) {
      setConfirmRemoveLogo(false);
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
      <div className="rounded-xl border border-stone-200 bg-white shadow-xs">
        <div className="border-b border-stone-200 px-5 py-4">
          <h2 className="text-sm font-semibold text-stone-900">
            {t("set.generalTitle")}
          </h2>
        </div>

        <form noValidate onSubmit={handleSubmit} className="space-y-4 p-5">
          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label className="mb-1 block text-xs font-semibold text-stone-600">
                {t("set.shopName")}
              </label>
              <input
                required
                value={shopName}
                onChange={(e) => setShopName(e.target.value)}
                className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-stone-600">
                {t("set.currencySymbol")}
              </label>
              <input
                required
                value={currencySymbol}
                onChange={(e) => setCurrencySymbol(e.target.value)}
                className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-stone-600">
                {t("set.currencyName")}
              </label>
              <input
                required
                value={currencyName}
                onChange={(e) => setCurrencyName(e.target.value)}
                className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-stone-600">
                {t("set.currencyPos")}
              </label>
              <select
                value={currencyPosition}
                onChange={(e) =>
                  setCurrencyPosition(e.target.value as CurrencyPosition)
                }
                className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:outline-none"
              >
                <option value="prefix">{t("set.posPrefix")}</option>
                <option value="suffix">{t("set.posSuffix")}</option>
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-stone-600">
                {t("set.defaultLang")}
              </label>
              <select
                value={defaultLanguage}
                onChange={(e) =>
                  setDefaultLanguage(e.target.value as LanguageCode)
                }
                className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:outline-none"
              >
                <option value="uk">Українська (UA)</option>
                <option value="en">English (EN)</option>
              </select>
            </div>

            <div className="rounded-lg border border-stone-200 bg-espresso-50 px-3.5 py-2.5 text-sm sm:col-span-2">
              <span className="text-stone-500">{t("set.preview")}: </span>
              <strong className="ml-1 text-base text-stone-900">{preview}</strong>
            </div>
          </div>

          <div className="flex justify-end border-t border-stone-200 pt-4">
            <button
              type="submit"
              disabled={updateSettings.isPending}
              className="rounded-lg bg-espresso-700 px-4 py-2 text-xs font-semibold text-white hover:bg-espresso-800 disabled:opacity-50"
            >
              {t("set.saveBtn")}
            </button>
          </div>
        </form>
      </div>

      <div className="space-y-5">
        {/* Shop Logo Card */}
        <div className="rounded-xl border border-stone-200 bg-white shadow-xs">
          <div className="border-b border-stone-200 px-5 py-4">
            <h2 className="text-sm font-semibold text-stone-900">
              {t("set.logoTitle")}
            </h2>
          </div>
          <div className="space-y-4 p-5">
            <p className="text-sm text-stone-600">{t("set.logoDesc")}</p>
            <div className="flex flex-wrap items-center gap-4">
              {settings?.logo_url ? (
                <div className="h-20 w-20 shrink-0 overflow-hidden rounded-2xl border border-stone-200 bg-white shadow-xs">
                  <img
                    src={settings.logo_url}
                    alt={settings.shop_name || "ShopMonitor"}
                    className="h-full w-full object-cover"
                  />
                </div>
              ) : (
                <div className="grid h-20 w-20 shrink-0 place-items-center rounded-2xl bg-gradient-to-br from-amber-700 to-espresso-800 text-white shadow-xs">
                  <Coffee className="h-9 w-9" />
                </div>
              )}

              <div className="space-y-2">
                <input
                  ref={logoInputRef}
                  type="file"
                  accept="image/png,image/jpeg,image/webp,image/gif"
                  onChange={handleLogoSelected}
                  className="hidden"
                />
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={uploadLogo.isPending}
                    onClick={() => logoInputRef.current?.click()}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-espresso-700 px-3.5 py-2 text-xs font-semibold text-white hover:bg-espresso-800 disabled:opacity-50"
                  >
                    <Upload className="h-3.5 w-3.5" />
                    {settings?.has_logo ? t("set.changeLogo") : t("set.uploadLogo")}
                  </button>
                  {settings?.has_logo && (
                    <button
                      type="button"
                      disabled={deleteLogo.isPending}
                      onClick={() => setConfirmRemoveLogo(true)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700 hover:bg-red-100 disabled:opacity-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      {t("set.removeLogo")}
                    </button>
                  )}
                </div>
                <div className="text-xs text-stone-400">{t("set.logoHint")}</div>
              </div>
            </div>
          </div>
        </div>

        {/* Backup Card */}
        <div className="rounded-xl border border-stone-200 bg-white shadow-xs">
          <div className="border-b border-stone-200 px-5 py-4">
            <h2 className="text-sm font-semibold text-stone-900">
              {t("set.dataTitle")}
            </h2>
          </div>
          <div className="space-y-4 p-5">
            <p className="text-sm text-stone-600">{t("set.backupDesc")}</p>
            <a
              href="/api/settings/backup"
              download
              className="inline-flex items-center gap-2 rounded-lg border border-stone-300 bg-white px-4 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-100"
            >
              <Download className="h-4 w-4" />
              {t("set.downloadBackup")}
            </a>
          </div>
        </div>
      </div>

      <ConfirmModal
        open={confirmRemoveLogo}
        title={t("confirm.removeLogo.title")}
        details={[t("confirm.removeLogo.d1")]}
        warningNote={t("confirm.removeLogo.note")}
        confirmLabel={t("set.removeLogo")}
        variant="danger"
        isPending={deleteLogo.isPending}
        onConfirm={handleConfirmRemoveLogo}
        onClose={() => setConfirmRemoveLogo(false)}
      />
    </div>
  );
}
