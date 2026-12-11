package main

import (
	"app/middlewares"
	"net/http"

	"github.com/gin-gonic/gin"
)

func main() {
	mainGin := gin.Default()

	mainGin.Use(middlewares.SecurityHeaders())

	mainGin.GET("/ping", func(ctx *gin.Context) {
		ctx.JSON(http.StatusOK, gin.H{
			"message": "pong",
		})
	})

	mainGin.Run(":9000")
}
