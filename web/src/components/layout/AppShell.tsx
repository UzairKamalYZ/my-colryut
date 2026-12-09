import type { ReactNode } from "react";
import { Link } from "@tanstack/react-router";
import {
  GitCompareArrows,
  Lightbulb,
  LayoutDashboard,
  type LucideIcon,
  Monitor,
  Moon,
  Package,
  Radar,
  ReceiptText,
  Sun,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Toaster } from "@/components/ui/sonner";
import { useTheme, type ThemePref } from "@/lib/theme";
import { cn } from "@/lib/utils";

interface NavItem {
  to: "/" | "/advice" | "/products" | "/receipts" | "/mappings" | "/crawler";
  label: string;
  short: string;
  icon: LucideIcon;
}

export const NAV: NavItem[] = [
  { to: "/", label: "Dashboard", short: "Home", icon: LayoutDashboard },
  { to: "/advice", label: "Advice", short: "Advice", icon: Lightbulb },
  { to: "/products", label: "Products", short: "Products", icon: Package },
  { to: "/receipts", label: "Receipts", short: "Receipts", icon: ReceiptText },
  { to: "/mappings", label: "Review mappings", short: "Review", icon: GitCompareArrows },
  { to: "/crawler", label: "Crawler", short: "Crawler", icon: Radar },
];

const THEME_ICON: Record<ThemePref, LucideIcon> = { system: Monitor, light: Sun, dark: Moon };
const THEME_NAME: Record<ThemePref, string> = { system: "system", light: "light", dark: "dark" };

function ThemeToggle({ pref, next, cycle }: Pick<ReturnType<typeof useTheme>, "pref" | "next" | "cycle">) {
  const Icon = THEME_ICON[pref];
  return (
    <Button
      variant="ghost"
      size="icon"
      onClick={cycle}
      aria-label={`Theme: ${THEME_NAME[pref]}. Switch to ${THEME_NAME[next]}`}
      title={`Theme: ${THEME_NAME[pref]}`}
    >
      <Icon aria-hidden="true" />
    </Button>
  );
}

function Brand() {
  return (
    <Link to="/" className="flex min-w-0 items-center gap-3" aria-label="Colruyt Intel, dashboard">
      <span className="rounded-md p-0.5 dark:bg-white">
        <img src="kamtech-logo.png" alt="" className="h-8 w-auto" width={48} height={32} />
      </span>
      <span className="truncate border-l border-border pl-3 font-display text-[15px] font-semibold">
        Colruyt Intel
      </span>
    </Link>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const theme = useTheme();
  return (
    <div className="flex min-h-dvh flex-col bg-background text-foreground">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-[60] focus:rounded-md focus:bg-primary focus:px-3 focus:py-2 focus:text-primary-foreground"
      >
        Skip to content
      </a>
      <header className="sticky top-0 z-40 border-b border-border/60 bg-background/85 backdrop-blur-md">
        <div className="container-page flex h-14 items-center justify-between gap-3 md:h-16">
          <Brand />
          <nav aria-label="Main" className="hidden items-center gap-1 md:flex">
            {NAV.map((item) => (
              <Link
                key={item.to}
                to={item.to}
                activeOptions={{ exact: item.to === "/" }}
                className="rounded-md px-3 py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-surface hover:text-foreground"
                activeProps={{ className: "!text-foreground bg-surface", "aria-current": "page" }}
              >
                {item.label}
              </Link>
            ))}
          </nav>
          <ThemeToggle pref={theme.pref} next={theme.next} cycle={theme.cycle} />
        </div>
      </header>

      {/* w-full: as a flex item with auto margins, main would otherwise shrink-wrap to
          its widest child (e.g. the scrollable cadence tabs) and overflow on phones. */}
      <main id="main" className="container-page w-full min-w-0 flex-1 pb-28 pt-5 md:pb-12 md:pt-8">
        {children}
      </main>

      <nav
        aria-label="Main"
        className="fixed inset-x-0 bottom-0 z-40 border-t border-border bg-background/95 pb-[env(safe-area-inset-bottom)] backdrop-blur-md md:hidden"
      >
        <ul className="grid grid-cols-6">
          {NAV.map((item) => (
            <li key={item.to}>
              <Link
                to={item.to}
                activeOptions={{ exact: item.to === "/" }}
                className={cn(
                  "flex min-h-14 flex-col items-center justify-center gap-0.5 px-0.5 text-[11px] font-medium text-muted-foreground",
                )}
                activeProps={{ className: "!text-primary", "aria-current": "page" }}
              >
                <item.icon aria-hidden="true" className="size-5" />
                <span className="max-w-full truncate">{item.short}</span>
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <Toaster theme={theme.resolved} position="top-center" />
    </div>
  );
}
