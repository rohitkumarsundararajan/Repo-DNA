// Entry point of the JavaScript part.
const { addToCart } = require("./cart");
const { findUser } = require("./db");

module.exports = { addToCart, findUser };
