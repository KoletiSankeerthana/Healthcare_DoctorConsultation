/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  webpack: (config, { dev }) => {
    // Use memory cache in dev on Windows/OneDrive to prevent corrupted PackFileCache snapshots and missing server chunks
    if (dev) {
      config.cache = { type: 'memory' };
    }
    return config;
  },
  images: {
    remotePatterns: [
      {
        protocol: 'https',
        hostname: 'images.unsplash.com',
      },
    ],
  },
  async rewrites() {
    return [
      {
        source: '/fastapi/:path*',
        destination: `${process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000'}/:path*`,
      },
      {
        source: '/docs',
        destination: 'http://127.0.0.1:8000/docs',
      },
      {
        source: '/openapi.json',
        destination: 'http://127.0.0.1:8000/openapi.json',
      },
      {
        source: '/redoc',
        destination: 'http://127.0.0.1:8000/redoc',
      },
    ];
  },
  async redirects() {
    return [
      {
        source: '/patient',
        destination: '/patient/dashboard',
        permanent: true,
      },
      {
        source: '/doctor',
        destination: '/doctor/dashboard',
        permanent: true,
      },
      {
        source: '/admin',
        destination: '/admin/dashboard',
        permanent: true,
      },
    ];
  },
};

export default nextConfig;
