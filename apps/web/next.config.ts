import type { NextConfig } from 'next';

const nextConfig: NextConfig = {
  output: 'export',
  basePath: '/dashboard',
  transpilePackages: [
    '@qag/api-contracts',
    '@qag/event-schemas',
    '@qag/shared-types',
    '@qag/stream-client',
    '@qag/agent-visualization',
  ],
};

export default nextConfig;
