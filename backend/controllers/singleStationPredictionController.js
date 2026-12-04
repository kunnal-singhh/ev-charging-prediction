const Station = require("../models/Station");
const { getLatestTimestamp, predictBatch } = require("../services/mlService");

const getSingleStationPrediction = async (req, res) => {
    try {
        const { stationId } = req.params;

        // Find station in MongoDB
        const station = await Station.findOne({
            stationId
        });

        if (!station) {
            return res.status(404).json({
                message: "Station not found"
            });
        }

        let timestamp = req.query.timestamp || null;

        try {
            if (!timestamp) {
                timestamp = await getLatestTimestamp();
            }

            // Ask ML service for prediction
            const result = await predictBatch([
                {
                    station_id: stationId,
                    timestamp
                }
            ]);

            const prediction = result.predictions[0];

            return res.json({
                stationId: station.stationId,
                name: station.name,
                siteId: station.siteId,
                spaceId: station.spaceId,
                connectorType: station.connectorType,
                totalConnectors: station.totalConnectors,
                prediction: {
                    prediction: prediction.prediction,
                    status: prediction.status,
                    occupancyProbability: prediction.occupancy_probability,
                    availabilityProbability: prediction.availability_probability,
                    predictionHorizonMinutes: prediction.prediction_horizon_minutes,
                    horizonMinutes: prediction.prediction_horizon_minutes
                },
                timestamp
            });
        } catch (mlError) {
            console.warn(
                "ML service unavailable for single station, serving fallback:",
                mlError.message
            );
            const isOccupied = station.status === "occupied";

            return res.json({
                stationId: station.stationId,
                name: station.name,
                siteId: station.siteId,
                spaceId: station.spaceId,
                connectorType: station.connectorType,
                totalConnectors: station.totalConnectors,
                mlFallback: true,
                prediction: {
                    prediction: isOccupied ? 1 : 0,
                    status: station.status || "available",
                    occupancyProbability: isOccupied ? 1 : 0,
                    availabilityProbability: isOccupied ? 0 : 1,
                    predictionHorizonMinutes: 30,
                    horizonMinutes: 30
                },
                timestamp: null
            });
        }
    } catch (error) {
        console.error(
            "Single station prediction error:",
            error
        );

        res.status(500).json({
            message: "Failed to generate station prediction"
        });
    }
};

module.exports = {
    getSingleStationPrediction
};
