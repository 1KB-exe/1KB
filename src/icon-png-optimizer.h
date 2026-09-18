#pragma once
#include <cstddef>
#include <cstdint>
#include <vector>

// Finds the smallest complete PNG among the true-color, indexed, and grayscale
// representations, row filters, palette orders, and zlib settings enumerated by
// the implementation. Pixels are BGRA; the true-color candidate preserves hidden RGB.
bool OptimizeTinyPng(uint32_t width,uint32_t height,const uint8_t* bgra,size_t size,
                     std::vector<uint8_t>& png);
bool TinyPngPixelsEqual(const std::vector<uint8_t>& a,const std::vector<uint8_t>& b);
