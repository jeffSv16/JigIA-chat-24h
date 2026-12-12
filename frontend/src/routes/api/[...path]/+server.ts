import { env } from '$env/dynamic/private';
import type { RequestHandler } from './$types';

const HOP_BY_HOP = new Set([
	'connection',
	'keep-alive',
	'proxy-authenticate',
	'proxy-authorization',
	'te',
	'trailers',
	'transfer-encoding',
	'upgrade',
	'host',
	'content-length'
]);

function joinedPath(path: string | undefined): string {
	return path ?? '';
}

async function forward(request: Request, path: string | undefined, search: string): Promise<Response> {
	const base = (env.API_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');
	const target = `${base}/api/${joinedPath(path)}${search}`;

	const headers = new Headers();
	request.headers.forEach((value, key) => {
		if (!HOP_BY_HOP.has(key.toLowerCase())) headers.set(key, value);
	});

	let response: Response;
	try {
		response = await fetch(target, {
			method: request.method,
			headers,
			body: request.method === 'GET' || request.method === 'HEAD' ? undefined : await request.arrayBuffer()
		});
	} catch {
		return new Response(JSON.stringify({ detail: 'Não consegui falar com a API.' }), {
			status: 502,
			headers: { 'content-type': 'application/json' }
		});
	}

	if (response.status === 204) {
		return new Response(null, { status: 204 });
	}

	const responseHeaders = new Headers();
	response.headers.forEach((value, key) => {
		if (!HOP_BY_HOP.has(key.toLowerCase())) responseHeaders.set(key, value);
	});

	return new Response(response.body, {
		status: response.status,
		headers: responseHeaders
	});
}

export const GET: RequestHandler = ({ params, url, request }) =>
	forward(request, params.path, url.search);

export const POST: RequestHandler = ({ params, url, request }) =>
	forward(request, params.path, url.search);

export const DELETE: RequestHandler = ({ params, url, request }) =>
	forward(request, params.path, url.search);
