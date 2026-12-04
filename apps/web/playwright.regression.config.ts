import baseConfig from "./playwright.config";

const regressionConfig = {
  ...baseConfig,
  webServer: [],
};
export default regressionConfig;
