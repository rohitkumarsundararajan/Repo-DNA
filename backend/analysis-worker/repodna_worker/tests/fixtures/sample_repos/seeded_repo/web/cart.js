// Planted: long parameter list.
function addToCart(cart, item, qty, price, coupon, region) {
  cart.push({ item, qty, price, coupon, region });
  return cart;
}

module.exports = { addToCart };
