import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { money, renderApp } from "@/test/renderApp";

describe("screens (mock API)", () => {
  it("Dashboard shows the next trip, comparisons, advice counts and the last crawl", async () => {
    renderApp("/");
    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
    expect(await screen.findByText("Friday 11/12")).toBeInTheDocument();
    expect(screen.getByText(/Big weekly · 39 items/)).toBeInTheDocument();
    expect(screen.getAllByText(money("104,19 €")).length).toBeGreaterThan(0);
    expect(screen.getByText("Price effect")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Buy now: 3 items" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Delay: 2 items" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Bulk: 1 items" })).toBeInTheDocument();
    expect(screen.getByText("Stopped")).toBeInTheDocument();
    // Predicted basket list
    expect(await screen.findByRole("link", { name: "Boni semi-skimmed milk 1 L" })).toBeInTheDocument();
  });

  it("Advice groups buy now / delay / bulk with savings and confidence", async () => {
    renderApp("/advice");
    expect(await screen.findByRole("heading", { name: "Advice" })).toBeInTheDocument();
    const buyNow = await screen.findByRole("region", { name: /Buy now \(3\)/ });
    expect(within(buyNow).getByText(/L'Oréal Excellence/)).toBeInTheDocument();
    const delay = screen.getByRole("region", { name: /Delay \(2\)/ });
    expect(within(delay).getByText(/Lay's Paprika crisps/)).toBeInTheDocument();
    const bulk = screen.getByRole("region", { name: /Bulk \(1\)/ });
    expect(within(bulk).getByText(/sunflower oil 5 L/)).toBeInTheDocument();
    expect(screen.getAllByText(/confidence$/).length).toBe(6);
  });

  it("Products lists, searches and filters by cadence", async () => {
    const user = userEvent.setup();
    renderApp("/products");
    expect(await screen.findByRole("link", { name: /Cucumber/ })).toBeInTheDocument();
    await user.type(screen.getByRole("searchbox", { name: "Search products" }), "crisps");
    await waitFor(() => expect(screen.queryByRole("link", { name: /Cucumber/ })).not.toBeInTheDocument());
    expect(screen.getByRole("link", { name: /Lay's Paprika crisps/ })).toBeInTheDocument();
    await user.clear(screen.getByRole("searchbox", { name: "Search products" }));
    await user.click(screen.getByRole("tab", { name: "Biweekly" }));
    expect(await screen.findByRole("link", { name: /semi-skimmed milk/ })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("link", { name: /Cucumber/ })).not.toBeInTheDocument());
  });

  it("Product detail shows price history, pattern and changes", async () => {
    renderApp("/products/34"); // L'Oréal hair colour, on promo
    expect(await screen.findByRole("heading", { name: /L'Oréal Excellence/ })).toBeInTheDocument();
    expect(screen.getByText("Price over time")).toBeInTheDocument();
    expect(screen.getByText("Buying pattern")).toBeInTheDocument();
    expect(screen.getByText("Promo started")).toBeInTheDocument();
    expect(await screen.findByText("Show the numbers")).toBeInTheDocument();
    expect(screen.getAllByText("Promo").length).toBeGreaterThan(0);
  });

  it("Receipts lists receipts and reports a status per uploaded file", async () => {
    const user = userEvent.setup({ applyAccept: false });
    const { container } = renderApp("/receipts");
    expect(await screen.findByRole("heading", { name: "Receipts" })).toBeInTheDocument();
    expect(await screen.findAllByText("Balanced")).not.toHaveLength(0);
    expect(screen.getByText("Mismatch")).toBeInTheDocument();
    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, [
      new File(["x"], "notes.txt", { type: "text/plain" }),
      new File(["%PDF"], "12042026.pdf", { type: "application/pdf" }),
      new File(["%PDF"], "12082026.pdf", { type: "application/pdf" }),
    ]);
    const results = await screen.findByRole("list", { name: "Upload results" });
    expect(await within(results).findByText("Imported")).toBeInTheDocument();
    expect(within(results).getByText("Rejected")).toBeInTheDocument();
    expect(within(results).getByText("Already imported")).toBeInTheDocument();
  });

  it("Review mappings offers confirm, ignore, candidates and a typed number", async () => {
    const user = userEvent.setup();
    renderApp("/mappings");
    expect(await screen.findByRole("heading", { name: "Review mappings" })).toBeInTheDocument();
    expect(await screen.findByText("Bananas (per kg)")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /Confirm/ }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("button", { name: /Ignore/ }).length).toBeGreaterThan(0);

    const card = screen.getByText("Pain gris tranché 800 g").closest("div.rounded-xl") as HTMLElement;
    await user.click(within(card).getByRole("button", { name: /Choose/ }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findAllByRole("button", { name: /^Use / })).toHaveLength(3);
    await user.type(within(dialog).getByLabelText(/technical article number/), "7200451");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByText("Pain gris tranché 800 g")).not.toBeInTheDocument());
  });

  it("Crawler shows runs, the backoff banner and a Run now button with cooldown", async () => {
    const user = userEvent.setup();
    renderApp("/crawler");
    expect(await screen.findByRole("heading", { name: "Crawler" })).toBeInTheDocument();
    expect(await screen.findByText(/Backoff after a block|Colruyt is blocking the crawler/)).toBeInTheDocument();
    expect(screen.getAllByText("OK").length).toBeGreaterThan(5);
    expect(screen.getByText("Blocked")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Run now" }));
    expect(await screen.findByRole("button", { name: "Run requested" })).toBeDisabled();
  });

  it("has a theme toggle and both navigations", async () => {
    const user = userEvent.setup();
    renderApp("/");
    expect(await screen.findAllByRole("navigation", { name: "Main" })).toHaveLength(2);
    const toggle = screen.getByRole("button", { name: /^Theme: system/ });
    await user.click(toggle);
    expect(window.localStorage.getItem("colruyt-intel:theme")).toBe("light");
    await user.click(screen.getByRole("button", { name: /^Theme: light/ }));
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(window.localStorage.getItem("colruyt-intel:theme")).toBe("dark");
  });
});
