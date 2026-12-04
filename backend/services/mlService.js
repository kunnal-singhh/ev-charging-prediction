const ML_API_URL =
    process.env.ML_API_URL ||
    "http://127.0.0.1:8000";

const ML_REQUEST_TIMEOUT_MS = Number(
    process.env.ML_REQUEST_TIMEOUT_MS || 45000
);


async function warmUpMlService() {
    try {
        await fetch(`${ML_API_URL}/health`, {
            signal: AbortSignal.timeout(ML_REQUEST_TIMEOUT_MS)
        });
    } catch {
        // Non-blocking warm-up ping for sleeping Render AI instances
    }
}


async function getLatestTimestamp() {
    const response = await fetch(
        `${ML_API_URL}/latest-timestamp`,
        {
            signal: AbortSignal.timeout(ML_REQUEST_TIMEOUT_MS)
        }
    );

    if (!response.ok) {
        const errorText = await response.text();
        throw new Error(
            `Failed to get latest timestamp: ${errorText}`
        );
    }

    const data = await response.json();

    if (!data.timestamp) {
        throw new Error(
            "Latest timestamp was not returned by ML service"
        );
    }

    return data.timestamp;
}


async function predictBatch(predictions) {

    const response = await fetch(
        `${ML_API_URL}/predict/batch`,
        {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                predictions
            }),
            signal: AbortSignal.timeout(ML_REQUEST_TIMEOUT_MS)
        }
    );

    if (!response.ok) {
        throw new Error(
            `ML API error: ${response.status}`
        );
    }

    return await response.json();
}


module.exports = {
    getLatestTimestamp,
    predictBatch,
    warmUpMlService
};