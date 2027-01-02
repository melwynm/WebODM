const path = require("path");

module.exports = {
  roots: ["./app/static/app/js"],
  moduleNameMapper: {
    "^.*\\.s?css$": "<rootDir>/app/static/app/js/tests/mocks/empty.scss.js",
    "^.*\\.png$": "<rootDir>/app/static/app/js/tests/mocks/empty.scss.js",
    "jquery": "<rootDir>/app/static/app/js/vendor/jquery-1.11.2.min.js",
    "SystemJS": "<rootDir>/app/static/app/js/tests/mocks/system.js",
    "ReactDOM": "react-dom"
  },
  setupFiles: [
    "<rootDir>/app/static/app/js/tests/setup/shims.js",
    "<rootDir>/app/static/app/js/tests/setup/setupTests.js",
    "<rootDir>/app/static/app/js/tests/setup/browserMock.js"
  ],
  transform: {
    // The configuration file is named, so that it also applies to the plugin
    // sources under coreplugins/, which have a package.json of their own
    "^.+\\.[tj]sx?$": ["babel-jest", { configFile: path.resolve(__dirname, ".babelrc") }]
  },
  transformIgnorePatterns: [],
  testEnvironment: "jsdom",
  testEnvironmentOptions: {
    url: "http://localhost:8000/"
  }
};
