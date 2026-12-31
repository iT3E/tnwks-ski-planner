// Public towns of Washington and Oregon where a person can start.
const LIST: [string, number, number][] = [
  ["Bellingham", 48.75, -122.48], ["Bend", 44.06, -121.31], ["Bremerton", 47.57, -122.63],
  ["Corvallis", 44.56, -123.26], ["Ellensburg", 47.0, -120.55], ["Eugene", 44.05, -123.09],
  ["Everett", 47.98, -122.2], ["Kennewick", 46.21, -119.14],
  ["Klamath Falls", 42.22, -121.78], ["La Grande", 45.32, -118.09], ["Longview", 46.14, -122.94],
  ["Medford", 42.33, -122.88], ["Moses Lake", 47.13, -119.28], ["Mount Vernon", 48.42, -122.33],
  ["Olympia", 47.04, -122.9], ["Pendleton", 45.67, -118.79], ["Portland", 45.52, -122.68],
  ["Pullman", 46.73, -117.18], ["Roseburg", 43.22, -123.34], ["Salem", 44.94, -123.04],
  ["Seattle", 47.61, -122.33], ["Spokane", 47.66, -117.43], ["Tacoma", 47.25, -122.44],
  ["Vancouver, WA", 45.63, -122.67], ["Walla Walla", 46.06, -118.34], ["Wenatchee", 47.42, -120.31],
  ["Yakima", 46.6, -120.51],
];
export const TOWNS = LIST.map(([name, lat, lon]) => ({ name, lat, lon }));
