CREATE UNIQUE INDEX observations_station_ts_product
  ON observations (station_id, ts, product);
