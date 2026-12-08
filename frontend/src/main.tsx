import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router";
import { RouteErrorBoundary } from "./components/layout/RouteErrorBoundary";
import { ThemeProvider } from "./components/layout/Theme";
import { FeedbackProvider } from "./components/ui/Feedback";
import { AppRoutes } from "./routes";
import "./styles/base.css";
import "./styles/components.css";
import "./styles/layout.css";
import "./styles/admin.css";
import "./styles/sources.css";
import "./styles/reader.css";

const queryClient = new QueryClient();
const router = createBrowserRouter([{ path: "*", element: <AppRoutes />, errorElement: <RouteErrorBoundary /> }]);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>
        <FeedbackProvider>
          <RouterProvider router={router} />
        </FeedbackProvider>
      </ThemeProvider>
    </QueryClientProvider>
  </StrictMode>,
);
