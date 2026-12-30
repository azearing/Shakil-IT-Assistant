import { describe, expect, it } from "vitest";
import { renderToString } from "react-dom/server";
import { App } from "./App";

describe("App shell", () => {
  it("explains when it is not connected to the local service", () => {
    const html = renderToString(<App connection={null} />);
    expect(html).toContain("not connected to its service");
    expect(html).not.toContain("Model Manager");
  });

  it("shows the starting state while settings load", () => {
    const html = renderToString(<App connection={{ port: 51234, token: "tok-abcdefghijklmnopqrstuvwxyz" }} />);
    expect(html).toContain("Starting Shakil");
    expect(html).not.toContain("tok-abcdefghijklmnopqrstuvwxyz");
  });
});
