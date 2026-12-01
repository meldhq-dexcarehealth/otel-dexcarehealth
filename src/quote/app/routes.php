<?php
// Copyright The OpenTelemetry Authors
// SPDX-License-Identifier: Apache-2.0



use OpenTelemetry\API\Globals;
use OpenTelemetry\API\Trace\Span;
use OpenTelemetry\API\Trace\SpanKind;
use Psr\Http\Message\ResponseInterface as Response;
use Psr\Http\Message\ServerRequestInterface as Request;
use Psr\Log\LoggerInterface;
use Slim\App;

/**
 * The number of items to quote for, or null when the request does not carry a usable one.
 * A positive whole number is accepted, sent as a JSON number or as a numeric string.
 */
function numberOfItems($jsonObject): ?int
{
    if (!is_array($jsonObject) || !array_key_exists('numberOfItems', $jsonObject)) {
        return null;
    }
    $value = $jsonObject['numberOfItems'];
    if (!is_int($value) && !is_string($value)) {
        return null;
    }
    if (preg_match('/^[1-9][0-9]{0,8}$/', (string) $value) !== 1) {
        return null;
    }
    return (int) $value;
}

function calculateQuote(int $numberOfItems): float
{
    $quote = 0.0;
    $childSpan = Globals::tracerProvider()->getTracer('manual-instrumentation')
        ->spanBuilder('calculate-quote')
        ->setSpanKind(SpanKind::KIND_INTERNAL)
        ->startSpan();
    $childSpan->addEvent('Calculating quote');

    try {
        $costPerItem = 8.99;
        $quote = round($costPerItem * $numberOfItems, 2);

        $childSpan->setAttribute('demo.shipping.quote.items_count', $numberOfItems);
        $childSpan->setAttribute('demo.shipping.quote.cost.total', $quote);

        $childSpan->addEvent('Quote calculated, returning its value');

        //manual metrics
        static $counter;
        $counter ??= Globals::meterProvider()
            ->getMeter('quotes')
            ->createCounter('quotes', 'quotes', 'number of quotes calculated');
        $counter->add(1, ['number_of_items' => $numberOfItems]);
    } catch (\Exception $exception) {
        $childSpan->recordException($exception);
    } finally {
        $childSpan->end();
        return $quote;
    }
}

return function (App $app) {
    $app->post('/getquote', function (Request $request, Response $response, LoggerInterface $logger) {
        $span = Span::getCurrent();
        $span->addEvent('Received get quote request, processing it');

        $numberOfItems = numberOfItems($request->getParsedBody());
        if ($numberOfItems === null) {
            // A request we cannot price used to be quoted as 0.00, which is free shipping. Say so instead.
            $span->addEvent('Rejected get quote request: numberOfItems is missing or not a positive whole number');
            $logger->warning('Rejected quote request', [
                'reason' => 'numberOfItems is missing or not a positive whole number',
            ]);
            $response->getBody()->write(json_encode([
                'error' => 'numberOfItems must be a positive whole number',
            ]));

            return $response
                ->withStatus(400)
                ->withHeader('Content-Type', 'application/json');
        }

        $data = calculateQuote($numberOfItems);

        $payload = json_encode($data);
        $response->getBody()->write($payload);

        $span->addEvent('Quote processed, response sent back', [
            'demo.shipping.quote.cost.total' => $data
        ]);
        //exported as an opentelemetry log (see dependencies.php)
        $logger->info('Calculated quote', [
            'total' => $data,
        ]);

        return $response
            ->withHeader('Content-Type', 'application/json');
    });
};
