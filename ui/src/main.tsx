import { RichTUI } from "./RichTUI";
import { createRoot } from "react-dom/client";
import { Menu } from "./Menu";
import { App } from "./App";
import "./app.css";

createRoot(document.getElementById("root")!).render(
  new URLSearchParams(location.search).get("surface") === "tui" ? (
    <RichTUI />
  ) : new URLSearchParams(location.search).get("surface") === "menu" ? (
    <Menu />
  ) : (
    <App />
  ),
);
