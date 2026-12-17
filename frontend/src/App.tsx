import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { DashboardPage } from "./pages/DashboardPage";
import { WarehousePage } from "./pages/WarehousePage";
import { RecipesPage } from "./pages/RecipesPage";
import { CategoriesPage } from "./pages/CategoriesPage";
import { SuppliersPage } from "./pages/SuppliersPage";
import { PackagesPage } from "./pages/PackagesPage";
import { ReceivingPage } from "./pages/ReceivingPage";
import { SalesPage } from "./pages/SalesPage";
import { WriteoffsPage } from "./pages/WriteoffsPage";
import { StocktakePage } from "./pages/StocktakePage";
import { FinancesPage } from "./pages/FinancesPage";
import { SettingsPage } from "./pages/SettingsPage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      retry: 1,
    },
  },
});

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Layout>
          <Routes>
            <Route path="/" element={<DashboardPage />} />
            <Route path="/warehouse" element={<WarehousePage />} />
            <Route path="/recipes" element={<RecipesPage />} />
            <Route path="/categories" element={<CategoriesPage />} />
            <Route path="/suppliers" element={<SuppliersPage />} />
            <Route path="/packages" element={<PackagesPage />} />
            <Route path="/receiving" element={<ReceivingPage />} />
            <Route path="/sales" element={<SalesPage />} />
            <Route path="/writeoffs" element={<WriteoffsPage />} />
            <Route path="/stocktake" element={<StocktakePage />} />
            <Route path="/finances" element={<FinancesPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Layout>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
