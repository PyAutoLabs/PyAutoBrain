// Worker entry. Only handlers may be exported here; the logic is in dispatch.mjs.
import { startNightly } from "./dispatch.mjs";

export default {
  async scheduled(_controller, env) {
    await startNightly(env);
  },
};
