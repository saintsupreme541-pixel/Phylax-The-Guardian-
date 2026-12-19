import React, { useEffect, useRef } from "react";
import * as echarts from "echarts/core";
import { BarChart, HeatmapChart, LineChart } from "echarts/charts";
import {
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  MarkPointComponent,
  TooltipComponent,
  VisualMapComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import type { EChartsCoreOption } from "echarts/core";
import type { ThemeMode } from "../../types/guardian";

echarts.use([
  LineChart,
  BarChart,
  HeatmapChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  DataZoomComponent,
  MarkLineComponent,
  MarkPointComponent,
  VisualMapComponent,
  CanvasRenderer,
]);

interface EChartProps {
  option: EChartsCoreOption;
  theme: ThemeMode;
  height?: number | string;
  ariaLabel: string;
  onPointClick?: (params: unknown) => void;
}

export const EChart: React.FC<EChartProps> = ({
  option,
  theme,
  height = 280,
  ariaLabel,
  onPointClick,
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const instanceRef = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const chart = echarts.init(el, undefined, { renderer: "canvas" });
    instanceRef.current = chart;

    const ro = new ResizeObserver(() => {
      chart.resize();
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      chart.dispose();
      instanceRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = instanceRef.current;
    if (!chart) return;
    const reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches ?? false;
    chart.setOption(
      {
        animation: !reducedMotion,
        animationDuration: reducedMotion ? 0 : 220,
        backgroundColor: "transparent",
        textStyle: {
          color: theme === "dark" ? "#94A3B8" : "#475569",
          fontFamily: '"DM Sans", "Inter", system-ui, sans-serif',
        },
        ...option,
      },
      { notMerge: true },
    );
  }, [option, theme]);

  useEffect(() => {
    const chart = instanceRef.current;
    if (!chart || !onPointClick) return;
    chart.on("click", onPointClick);
    return () => {
      chart.off("click", onPointClick);
    };
  }, [onPointClick]);

  return (
    <div
      ref={containerRef}
      style={{ height, width: "100%" }}
      role="img"
      aria-label={ariaLabel}
    />
  );
};
