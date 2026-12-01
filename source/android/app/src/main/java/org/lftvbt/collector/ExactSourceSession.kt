package org.lftvbt.collector

import java.math.BigInteger

/** The collector writes exact numeric uint64 IDs in the result and terminal STATUS.
 * Android JSONObject parses high-bit numbers as Double; never use that lossy value
 * for identity or reserialization. Require the two original numeric tokens to agree. */
internal object ExactSourceSession {
    fun fromResult(source: String): BigInteger {
        val tokens = Regex("\"session\"\\s*:\\s*([0-9]+)(?=\\s*[,}])")
            .findAll(source).map { it.groupValues[1].toULong() }.toList()
        require(tokens.size == 2 && tokens[0] != 0UL && tokens[0] == tokens[1]) {
            "Missing, ambiguous or mismatched exact source session IDs"
        }
        return BigInteger(tokens[0].toString())
    }
}
