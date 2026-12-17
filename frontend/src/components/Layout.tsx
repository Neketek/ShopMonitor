import { useEffect, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import {
  Coffee,
  LayoutDashboard,
  Package,
  BookOpen,
  Boxes,
  Tag,
  Truck,
  PackagePlus,
  ShoppingBag,
  Trash2,
  ClipboardCheck,
  Wallet,
  Settings,
  Menu,
  X,
} from "lucide-react";
import { useAppSettings } from "../lib/queries";
import { useT } from "../lib/i18n";
import { useUiStore } from "../store/uiStore";

const DEFAULT_FAVICON =
  "data:image/svg+xml," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="8" fill="#5c3317"/><path d="M9 11h10v7a4 4 0 0 1-4 4h-2a4 4 0 0 1-4-4v-7zm10 1h2a2 2 0 0 1 0 4h-2" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  );

const NAV_ITEMS = [
  { to: "/", labelKey: "nav.dashboard", icon: LayoutDashboard, end: true },
  { to: "/warehouse", labelKey: "nav.warehouse", icon: Package },
  { to: "/recipes", labelKey: "nav.recipes", icon: BookOpen },
  { to: "/categories", labelKey: "nav.categories", icon: Tag },
  { to: "/suppliers", labelKey: "nav.suppliers", icon: Truck },
  { to: "/packages", labelKey: "nav.packages", icon: Boxes },
  { to: "/receiving", labelKey: "nav.receiving", icon: PackagePlus },
  { to: "/sales", labelKey: "nav.sales", icon: ShoppingBag },
  { to: "/writeoffs", labelKey: "nav.writeoffs", icon: Trash2 },
  { to: "/stocktake", labelKey: "nav.stocktake", icon: ClipboardCheck },
  { to: "/finances", labelKey: "nav.finances", icon: Wallet },
  { to: "/settings", labelKey: "nav.settings", icon: Settings },
];

export function Layout({ children }: { children: ReactNode }) {
  const { t, lang } = useT();
  const { data: settings } = useAppSettings();
  const setLang = useUiStore((s) => s.setLang);
  const initLangFromSettings = useUiStore((s) => s.initLangFromSettings);
  const mobileMenuOpen = useUiStore((s) => s.mobileMenuOpen);
  const setMobileMenuOpen = useUiStore((s) => s.setMobileMenuOpen);
  const toasts = useUiStore((s) => s.toasts);
  const dismissToast = useUiStore((s) => s.dismissToast);
  const location = useLocation();

  useEffect(() => {
    if (settings?.default_language) {
      initLangFromSettings(settings.default_language);
    }
  }, [settings?.default_language, initLangFromSettings]);

  // Keep browser tab favicon in sync with custom shop logo
  useEffect(() => {
    let link = document.querySelector<HTMLLinkElement>("link[rel='icon']");
    if (settings?.logo_url) {
      if (!link) {
        link = document.createElement("link");
        link.rel = "icon";
        document.head.appendChild(link);
      }
      link.href = settings.logo_url;
    } else if (link && link.href.includes("/api/settings/logo")) {
      link.href = DEFAULT_FAVICON;
    }
  }, [settings?.logo_url]);

  const activeNav = NAV_ITEMS.find((item) =>
    item.end ? location.pathname === item.to : location.pathname.startsWith(item.to),
  );
  const pageTitle = activeNav ? t(activeNav.labelKey) : t("nav.dashboard");

  return (
    <div className="flex min-h-screen">
      {/* Mobile sidebar backdrop */}
      {mobileMenuOpen && (
        <div
          className="fixed inset-0 z-30 bg-stone-950/40 lg:hidden"
          onClick={() => setMobileMenuOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-64 flex-col bg-espresso-950 px-3.5 py-5 text-stone-200 transition-transform duration-200 lg:static lg:translate-x-0 ${
          mobileMenuOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="mb-4 flex items-center justify-between border-b border-white/10 px-2 pb-4">
          <div className="flex items-center gap-3">
            {settings?.logo_url ? (
              <div className="h-10 w-10 shrink-0 overflow-hidden rounded-xl bg-white shadow-sm ring-1 ring-white/15">
                <img
                  src={settings.logo_url}
                  alt={settings.shop_name || "ShopMonitor"}
                  className="h-full w-full object-cover"
                />
              </div>
            ) : (
              <div className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-amber-700 to-espresso-800 text-white shadow-sm">
                <Coffee className="h-5 w-5" />
              </div>
            )}
            <div className="min-w-0">
              <div className="truncate text-sm font-semibold text-white">
                {settings?.shop_name || "Coffee Shop"}
              </div>
              <div className="text-[11px] text-stone-400">ShopMonitor</div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setMobileMenuOpen(false)}
            className="rounded-lg p-1 text-stone-400 hover:bg-white/10 hover:text-white lg:hidden"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav className="flex flex-1 flex-col gap-1">
          {NAV_ITEMS.map(({ to, labelKey, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              onClick={() => setMobileMenuOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition ${
                  isActive
                    ? "bg-espresso-700 text-white shadow-sm"
                    : "text-stone-300 hover:bg-white/10 hover:text-white"
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0 opacity-90" />
              <span>{t(labelKey)}</span>
            </NavLink>
          ))}
        </nav>
      </aside>

      {/* Main area */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-15 items-center justify-between border-b border-stone-200 bg-white/95 px-4 backdrop-blur-sm sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              aria-label="Open menu"
              className="rounded-lg border border-stone-200 p-2 text-stone-700 hover:bg-stone-100 lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>
            <h1 className="text-lg font-semibold text-stone-900">{pageTitle}</h1>
          </div>

          <div className="flex items-center gap-2.5">
            <span className="rounded-full border border-stone-200 bg-stone-100 px-3 py-1 text-xs font-semibold text-stone-600">
              {settings?.currency_symbol || "$"} {settings?.currency_name || "USD"}
            </span>
            <div
              role="group"
              aria-label="Language"
              className="inline-flex rounded-full border border-stone-200 bg-stone-100 p-0.5"
            >
              {(["uk", "en"] as const).map((code) => (
                <button
                  key={code}
                  type="button"
                  onClick={() => setLang(code)}
                  className={`rounded-full px-2.5 py-1 text-xs font-semibold transition ${
                    lang === code
                      ? "bg-white text-stone-900 shadow-xs"
                      : "text-stone-500 hover:text-stone-800"
                  }`}
                >
                  {code === "uk" ? "UA" : "EN"}
                </button>
              ))}
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-7xl flex-1 p-4 sm:p-6">
          {children}
        </main>
      </div>

      {/* Toast notifications */}
      <div className="fixed right-4 bottom-4 z-50 flex flex-col gap-2">
        {toasts.map((toast) => (
          <div
            key={toast.id}
            onClick={() => dismissToast(toast.id)}
            className={`cursor-pointer rounded-lg px-4 py-2.5 text-sm font-medium text-white shadow-lg transition ${
              toast.kind === "error"
                ? "bg-red-700"
                : toast.kind === "success"
                  ? "bg-emerald-700"
                  : "bg-espresso-950"
            }`}
          >
            {toast.text}
          </div>
        ))}
      </div>
    </div>
  );
}
