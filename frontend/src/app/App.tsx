/**
 * ============================================================================
 * Hela360 Enterprise Application
 * ============================================================================
 *
 * Root application component.
 *
 * Responsibilities
 * ----------------
 * • Bootstrap the application router
 * • Render the route tree
 * • Provide a consistent fallback while lazy-loaded routes are loading
 * ============================================================================
 */

import { Suspense } from "react";
import { RouterProvider } from "react-router-dom";

import { LoadingState } from "@/components/page/LoadingState";

import { router } from "./router";

/* ============================================================================
 * Application
 * ============================================================================
 */

export function App() {
  return (
    <Suspense
      fallback={
        <LoadingState
          title="Loading page..."
          description="Please wait while the application loads."
        />
      }
    >
      <RouterProvider router={router} />
    </Suspense>
  );
}

export default App;
