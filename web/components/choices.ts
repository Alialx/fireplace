/** The pages, in the order Fireplace works and of the stockings. */
export const VIEWS = [
  { href: "/dependencies", name: "Dependency Explorer", step: "Dependencies", about: "See which code uses which API" },
  { href: "/impact", name: "Change Impact", step: "Impact", about: "See what an API change breaks" },
  { href: "/repairs", name: "Repair History", step: "Repairs", about: "Compare the fixes that were tried" },
];

/** The recorded runs in `data/`, in the order of the presents. */
export const REPOSITORIES = [
  { name: "fireplace-demo", language: "Python" },
  { name: "fireplace-demo-ts", language: "TypeScript" },
];
