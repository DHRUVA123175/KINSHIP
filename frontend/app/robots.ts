import type { MetadataRoute } from "next";

/** Only the public pages may be indexed; everything behind sign-in holds care records. */
export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      { userAgent: "*", allow: ["/$", "/login"], disallow: ["/dashboard", "/subjects", "/settings", "/api"] },
    ],
  };
}
