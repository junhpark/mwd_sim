// The sites and rigs of the example scenarios as the server describes them
// (samples.json is written from `mwd_sim.report.site.describe`; tests/test_site.py
// keeps it so). For the unit tests and for the view of the models alone.

import type { Schemas } from "../api/client";
import raw from "./samples.json";

export interface Sample {
  site: Schemas["Site"];
  rig: Schemas["Rig"];
}

export const SAMPLES = raw as Record<"bench" | "drift" | "fan" | "dth", Sample>;
