import { readFileSync, writeFileSync } from 'node:fs';
import type { GraphMap } from '../src/graphData';
import { layoutGraph } from '../src/layoutGraph';

const [input, output] = process.argv.slice(2);
if (!input || !output) throw new Error('Usage: precompute-layout.ts input.json output.json');
const map = JSON.parse(readFileSync(input, 'utf8')) as GraphMap;
const laidOut = layoutGraph(map);
writeFileSync(output, JSON.stringify(laidOut));
