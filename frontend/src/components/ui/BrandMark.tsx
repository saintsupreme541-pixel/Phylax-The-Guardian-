import React from "react";

export const BrandMark: React.FC<{ size?: number }> = ({ size = 26 }) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 28 28"
    fill="none"
    aria-hidden="true"
    className="shrink-0"
  >
    <rect x="2" y="2" width="24" height="24" rx="6" fill="var(--bg-elevated)" stroke="var(--border-strong)" strokeWidth="1.5" />
    <path
      d="M14 6.5L20 9.4V14.4C20 17.9 17.4 20.9 14 21.8C10.6 20.9 8 17.9 8 14.4V9.4L14 6.5Z"
      stroke="var(--accent-primary)"
      strokeWidth="1.6"
      strokeLinejoin="round"
    />
    <path
      d="M11.6 14.2L13.3 15.9L16.7 12.2"
      stroke="var(--status-healthy)"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
);
