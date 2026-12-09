import {
  createHashHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Link,
  Outlet,
  type RouterHistory,
} from "@tanstack/react-router";
import { AppShell } from "@/components/layout/AppShell";
import { EmptyBlock } from "@/components/page";
import { AdviceScreen } from "@/screens/Advice";
import { CrawlerScreen } from "@/screens/Crawler";
import { DashboardScreen } from "@/screens/Dashboard";
import { MappingsScreen } from "@/screens/Mappings";
import { ProductDetailScreen } from "@/screens/ProductDetail";
import { ProductsScreen } from "@/screens/Products";
import { ReceiptsScreen } from "@/screens/Receipts";

const rootRoute = createRootRoute({
  component: () => (
    <AppShell>
      <Outlet />
    </AppShell>
  ),
  notFoundComponent: () => (
    <EmptyBlock>
      Page not found.{" "}
      <Link to="/" className="font-medium text-primary hover:underline">
        Back to the dashboard
      </Link>
    </EmptyBlock>
  ),
});

const productRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/products/$id",
  component: ProductRoute,
});

function ProductRoute() {
  const { id } = productRoute.useParams();
  return <ProductDetailScreen key={id} id={Number(id)} />;
}

const routeTree = rootRoute.addChildren([
  createRoute({ getParentRoute: () => rootRoute, path: "/", component: DashboardScreen }),
  createRoute({ getParentRoute: () => rootRoute, path: "/advice", component: AdviceScreen }),
  createRoute({ getParentRoute: () => rootRoute, path: "/products", component: ProductsScreen }),
  productRoute,
  createRoute({ getParentRoute: () => rootRoute, path: "/receipts", component: ReceiptsScreen }),
  createRoute({ getParentRoute: () => rootRoute, path: "/mappings", component: MappingsScreen }),
  createRoute({ getParentRoute: () => rootRoute, path: "/crawler", component: CrawlerScreen }),
]);

/**
 * Hash history: the document URL never changes, so relative API URLs (`api/...`) always
 * resolve against wherever the SPA is mounted, and the server needs no deep-link fallback.
 */
export function createAppRouter(history: RouterHistory = createHashHistory()) {
  return createRouter({ routeTree, history, defaultPreload: "intent", scrollRestoration: true });
}

declare module "@tanstack/react-router" {
  interface Register {
    router: ReturnType<typeof createAppRouter>;
  }
}
