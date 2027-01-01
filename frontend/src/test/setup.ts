// Gemeinsame Einrichtung für Vitest: DOM-Matcher und Aufräumen nach jedem Test.
import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(() => cleanup());
