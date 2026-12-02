// Small SVG charts for the report pages, drawn with the theme's colours (see the .chart classes in app.css).
(function () {
    const SVG_NS = 'http://www.w3.org/2000/svg';
    const WIDTH = 720;
    const HEIGHT = 320;
    const MARGIN = { top: 16, right: 24, bottom: 36, left: 88 };
    const TARGET_TICKS = 5;
    const axisNumber = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
    let chartCount = 0;

    function svgElement(name, attributes, className) {
        const element = document.createElementNS(SVG_NS, name);
        Object.entries(attributes || {}).forEach(([key, value]) => element.setAttribute(key, value));
        if (className) element.setAttribute('class', className);
        return element;
    }

    // A round step (1, 2 or 5 times a power of ten) that spreads the range over about TARGET_TICKS gridlines
    function niceStep(range) {
        const raw = range / TARGET_TICKS;
        const magnitude = Math.pow(10, Math.floor(Math.log10(raw)));
        const fraction = raw / magnitude;
        const multiple = fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 5 ? 5 : 10;
        return multiple * magnitude;
    }

    // The axis runs between round numbers just outside the data, so the line never touches the edge of the chart
    function axisScale(values) {
        let min = Math.min(...values);
        let max = Math.max(...values);
        const padding = max === min ? (Math.abs(max) * 0.1 || 1) : (max - min) * 0.05;
        min -= padding;
        max += padding;
        const step = niceStep(max - min);
        return { min: Math.floor(min / step) * step, max: Math.ceil(max / step) * step, step };
    }

    // Draws a filled line chart of points ({ label, value, tooltip }) into the <svg> element and returns the axis
    // minimum, so the page can say when the vertical axis does not start at zero. An empty list clears the chart.
    function areaChart(svg, points) {
        svg.replaceChildren();
        svg.setAttribute('viewBox', `0 0 ${WIDTH} ${HEIGHT}`);
        if (points.length === 0) return null;

        const scale = axisScale(points.map(point => point.value));
        const left = MARGIN.left;
        const right = WIDTH - MARGIN.right;
        const top = MARGIN.top;
        const bottom = HEIGHT - MARGIN.bottom;
        const x = index => points.length === 1 ? (left + right) / 2 : left + (right - left) * index / (points.length - 1);
        const y = value => bottom - (bottom - top) * (value - scale.min) / (scale.max - scale.min);

        chartCount += 1;
        const gradientId = `chartFill${chartCount}`;
        const gradient = svgElement('linearGradient', { id: gradientId, x1: '0', y1: '0', x2: '0', y2: '1' });
        gradient.append(svgElement('stop', { offset: '0' }, 'chart__stop-top'), svgElement('stop', { offset: '1' }, 'chart__stop-bottom'));
        const defs = svgElement('defs');
        defs.append(gradient);
        svg.append(defs);

        const tickCount = Math.round((scale.max - scale.min) / scale.step);
        for (let tick = 0; tick <= tickCount; tick++) {
            const value = scale.min + tick * scale.step;
            svg.append(svgElement('line', { x1: left, x2: right, y1: y(value), y2: y(value) }, 'chart__grid'));
            const label = svgElement('text', { x: left - 8, y: y(value), 'text-anchor': 'end', 'dominant-baseline': 'middle' }, 'chart__label');
            label.textContent = axisNumber.format(value);
            svg.append(label);
        }

        const linePoints = points.map((point, index) => `${x(index)},${y(point.value)}`);
        svg.append(svgElement('polygon', { points: [`${x(0)},${bottom}`, ...linePoints, `${x(points.length - 1)},${bottom}`].join(' '), fill: `url(#${gradientId})` }, 'chart__area'));
        svg.append(svgElement('polyline', { points: linePoints.join(' ') }, 'chart__line'));

        points.forEach((point, index) => {
            const label = svgElement('text', { x: x(index), y: bottom + 20, 'text-anchor': 'middle' }, 'chart__label');
            label.textContent = point.label;
            svg.append(label);
            const dot = svgElement('circle', { cx: x(index), cy: y(point.value), r: 4 }, 'chart__dot');
            const tooltip = svgElement('title');
            tooltip.textContent = point.tooltip || String(point.value);
            dot.append(tooltip);
            svg.append(dot);
        });
        return scale.min;
    }

    window.otmCharts = { areaChart };
})();
