import type { NextConfig } from "next";

const config: NextConfig = {
  // The container image ships only the files the server needs.
  output: process.env.BUILD_STANDALONE ? "standalone" : undefined,
};

export default config;
