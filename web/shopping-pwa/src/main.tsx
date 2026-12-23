import React from "react";
import ReactDOM from "react-dom/client";
import ShoppingApp from "./shopping-app";
import "./styles.css";

if ("serviceWorker" in navigator && import.meta.env.PROD) {
  window.addEventListener("load", () => {
    void navigator.serviceWorker.register("./service-worker.js");
  });
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ShoppingApp />
  </React.StrictMode>,
);
