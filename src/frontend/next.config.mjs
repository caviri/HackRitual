/** @type {import('next').NextConfig} */
const nextConfig = {
  // Production is a static export served by FastAPI. The development server
  // needs same-origin requests too, including private downloads and portraits.
  ...(process.env.NODE_ENV === 'development'
    ? {
        skipTrailingSlashRedirect: true,
        async rewrites() {
          const backend = process.env.HACKRITUAL_DEV_API ?? 'http://127.0.0.1:7860';
          return [
            { source: '/api/:path*', destination: `${backend}/api/:path*` },
            { source: '/uploads/:path*', destination: `${backend}/uploads/:path*` },
            { source: '/pages/:slug/', destination: '/pages/' },
          ];
        },
      }
    : { output: 'export' }),
  trailingSlash: true,
  images: { unoptimized: true },
};

export default nextConfig;
